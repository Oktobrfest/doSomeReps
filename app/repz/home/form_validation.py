import re
import os

from flask import current_app


VALID_FILENAME_RE = re.compile(r'^[a-zA-Z0-9_. !@#$%^&()\-]+$')


def is_valid_characters(filename):
    return VALID_FILENAME_RE.match(filename) is not None


def validate_filename(filename):
    """
    Validates the filename to ensure it's safe and follows the rules:
    - Must not start with a dot and have no other periods (e.g., '.jpg' is invalid).
    - Must have a valid extension.
    - Must not contain invalid characters.

    Returns (ok, error_message).
    """
    if not filename:  # Check if filename is empty or None
        return True, None

    # Check if filename starts with a period and doesn't contain another period
    if filename.startswith('.') and filename.count('.') == 1:
        return False, "Filename cannot start with a period and have no extension."

    if not is_valid_characters(filename):
        return False, "Filename contains invalid characters."

    # Check for a valid extension
    if not os.path.splitext(filename)[1]:  # If there's no file extension
        return False, "Filename must have a valid extension."

    return True, None


def file_extension(filename):
    """Everything after the first dot, lowercased, as the upload rules compare it."""
    return filename.split(".", 1)[1].lower() if "." in filename else ""


def allowed_file(filename):
    return file_extension(filename) in current_app.config['ALLOWED_EXTENSIONS']


def uploadable_extensions(user):
    """The image extensions `user` may upload: admin-only ones are left out for everyone else."""
    allowed = current_app.config['ALLOWED_EXTENSIONS']
    if user.is_admin:
        return allowed
    return allowed - current_app.config['ADMIN_ONLY_EXTENSIONS']
