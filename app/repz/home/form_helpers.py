import datetime
import os

from flask import current_app
from flask_login import current_user
from werkzeug.utils import secure_filename

from .form_validation import allowed_file, file_extension, uploadable_extensions, validate_filename
from ..models import q_pic, question
from ..s3_ext import get_s3

# Which part of a question each stored picture belongs to. The upload field
# names, the `q_pic.pic_type` column and the editors' three image strips are all
# the same three things, named once here.
PIC_PART_BY_TYPE = {
    "question_image": "question",
    "hint_image": "hint",
    "answer_pics": "answer",
}


def gen_unique_filename(filename):
    base_name, extension = os.path.splitext(filename)
    timestamp = datetime.datetime.now().strftime('%Y-%m-%d__T%H-%M-%S__MS%f')
    # STILL NEED TO ADD A RANDOM NUMBER IN CASE THEY USE MULTI-SAME NAMES IN SAME REQUEST!
    return f"{base_name}__{timestamp}{extension}"


def _accepted_uploads(request):
    """The request's uploads that pass the upload rules, as (pic_type, pic, filename).

    Raises ValueError on the first rejected file, before anything is written, so
    a request's pictures are saved whole or not at all.
    """
    uploadable = uploadable_extensions(current_user)
    accepted = []
    for pic_type in PIC_PART_BY_TYPE:
        for pic in request.files.getlist(pic_type):
            if not (pic and allowed_file(pic.filename)):
                continue
            if file_extension(pic.filename) not in uploadable:
                raise ValueError(
                    f"Only admins can upload .{file_extension(pic.filename)} files."
                )
            filename = secure_filename(pic.filename)
            val, err = validate_filename(filename)
            if val == False:
                current_app.logger.warning("Rejected upload: %s", err)
                raise ValueError(err)
            accepted.append((pic_type, pic, filename))
    return accepted


def save_pictures(question, request) -> question:
    """Saves picture to UPLOADED_IMAGES_DEST & S3 Bucket! & adds that URL to q_pic model, but doesn't commit that final part. Need to commit it to save the pic to the question. """
    file_directory = current_app.config['UPLOADED_IMAGES_DEST']
    for pic_type, pic, filename in _accepted_uploads(request):
        picname = gen_unique_filename(filename)
        file_path = os.path.join(file_directory, picname)
        pic.save(file_path)
        ExtraArgs = {"Metadata": {"x-amz-meta-pic_type": pic_type}}
        location_string = get_s3().upload_file_to_s3(
            file_name = file_path,
            ExtraArgs = ExtraArgs,
            object_name = picname
        )
        question.pics.append(
            q_pic(pic_string=location_string, pic_type=pic_type)
        )

    return question