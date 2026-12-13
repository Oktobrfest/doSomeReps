import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from flask import Flask
from werkzeug.datastructures import MultiDict

# Add the parent directory of 'repz' to the Python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))


class FakeQuery:
    """Records what a view filtered on, and answers with a canned row."""

    def __init__(self, result):
        self.result = result
        self.criteria = []
        self.loader_options = []

    def options(self, *options):
        self.loader_options.extend(options)
        return self

    def filter(self, *criteria):
        self.criteria.extend(criteria)
        return self

    def filter_by(self, **_criteria):
        return self

    def first(self):
        return self.result


class FakeSession:
    def __init__(self, result=None):
        self.query_obj = FakeQuery(result)
        self.deleted = []
        self.commits = 0

    def query(self, *_entities):
        return self.query_obj

    def delete(self, obj):
        self.deleted.append(obj)

    def commit(self):
        self.commits += 1


def criteria_sql(fake_session):
    return [str(c) for c in fake_session.query_obj.criteria]


class TestOwnedQuestionLookup(unittest.TestCase):
    """`_owned_question` is the single gate both editors go through."""

    def setUp(self):
        self.app = Flask(__name__)
        self.app.config['TESTING'] = True

    def _lookup(self, result, *options):
        from repz.ajax.quest_ajx import quest_ajx as module

        fake_session = FakeSession(result)
        with self.app.test_request_context():
            with patch.object(module, 'session', fake_session), \
                 patch.object(module, 'current_user', SimpleNamespace(id=7)):
                found = module._owned_question(42, *options)
        return found, fake_session

    def test_filters_on_both_id_and_author(self):
        _, fake_session = self._lookup(None)
        sql = ' '.join(criteria_sql(fake_session))

        self.assertIn('question.question_id', sql)
        self.assertIn('question.created_by', sql)

    def test_returns_the_row_when_the_caller_owns_it(self):
        row = SimpleNamespace(question_id=42, created_by=7)
        found, _ = self._lookup(row)
        self.assertIs(found, row)

    def test_returns_none_when_someone_else_owns_it(self):
        found, _ = self._lookup(None)
        self.assertIsNone(found)


class TestSaveqOwnership(unittest.TestCase):
    """A forged question id must not reach the update."""

    def setUp(self):
        self.app = Flask(__name__)
        self.app.config['TESTING'] = True

    def _post(self, result):
        from repz.ajax.quest_ajx import quest_ajx as module

        payload = {
            'id': 42,
            'question_text': 'Whose question is this?',
            'hint': '',
            'answer': 'Not yours.',
            'privacy': False,
            'categories': [],
            'pics_by_type': {'hint': [], 'answer': [], 'question': []},
        }
        fake_session = FakeSession(result)

        with self.app.test_request_context(
            method='POST', data={'question': json.dumps(payload)}
        ):
            with patch.object(module, 'session', fake_session), \
                 patch.object(module, 'current_user', SimpleNamespace(id=7)), \
                 patch.object(module, 'save_pictures') as save_pictures, \
                 patch.object(module, 'delete_pic') as delete_pic:
                response = module.saveq.__wrapped__()

        return response, fake_session, save_pictures, delete_pic

    def test_foreign_question_is_rejected(self):
        response, _, _, _ = self._post(None)
        _, status = response
        self.assertEqual(status, 404)

    def test_foreign_question_changes_nothing(self):
        _, fake_session, save_pictures, delete_pic = self._post(None)

        self.assertEqual(fake_session.commits, 0)
        save_pictures.assert_not_called()
        delete_pic.assert_not_called()

    def test_lookup_is_scoped_to_the_caller(self):
        _, fake_session, _, _ = self._post(None)
        self.assertIn(
            'question.created_by', ' '.join(criteria_sql(fake_session))
        )


class TestDeleteqOwnership(unittest.TestCase):
    """Same gate, and nothing may be removed from S3 before it passes."""

    def setUp(self):
        self.app = Flask(__name__)
        self.app.config['TESTING'] = True

    def _post(self, result):
        from repz.ajax.quest_ajx import quest_ajx as module

        fake_session = FakeSession(result)

        with self.app.test_request_context(method='POST', json={'id': 42}):
            with patch.object(module, 'session', fake_session), \
                 patch.object(module, 'current_user', SimpleNamespace(id=7)), \
                 patch.object(module, 'delete_pic') as delete_pic:
                response = module.deleteq.__wrapped__()

        return response, fake_session, delete_pic

    def test_foreign_question_is_rejected(self):
        response, _, _ = self._post(None)
        _, status = response
        self.assertEqual(status, 404)

    def test_foreign_question_is_not_deleted(self):
        _, fake_session, delete_pic = self._post(None)

        self.assertEqual(fake_session.deleted, [])
        self.assertEqual(fake_session.commits, 0)
        delete_pic.assert_not_called()

    def test_lookup_is_scoped_to_the_caller(self):
        _, fake_session, _ = self._post(None)
        self.assertIn(
            'question.created_by', ' '.join(criteria_sql(fake_session))
        )


class TestGetqAndDeleteAudioOwnership(unittest.TestCase):
    """Reading a question, or deleting its audio, goes through the same gate."""

    def setUp(self):
        self.app = Flask(__name__)
        self.app.config['TESTING'] = True

    def test_getq_rejects_a_foreign_question(self):
        from repz.ajax.quest_ajx import quest_ajx as module

        with self.app.test_request_context(method='POST', json=42):
            with patch.object(module, '_owned_question', return_value=None) as owned:
                _, status = module.getq.__wrapped__()

        owned.assert_called_once_with(42)
        self.assertEqual(status, 404)

    def test_delete_audio_leaves_a_foreign_question_untouched(self):
        from repz.ajax.quest_ajx import quest_ajx as module

        fake_session = FakeSession(SimpleNamespace(question_id=42, object_key='k'))

        with self.app.test_request_context(method='POST', json={'audio_id': 5}):
            with patch.object(module, 'session', fake_session), \
                 patch.object(module, '_owned_question', return_value=None) as owned, \
                 patch.object(module, 'get_s3') as get_s3:
                _, status = module.delete_audio.__wrapped__()

        owned.assert_called_once_with(42)
        self.assertEqual(status, 404)
        get_s3.assert_not_called()
        self.assertEqual(fake_session.deleted, [])
        self.assertEqual(fake_session.commits, 0)


class TestRateqOwnership(unittest.TestCase):
    """A quiz entry belonging to someone else cannot be rated through."""

    def test_foreign_quiz_entry_is_rejected(self):
        from repz.ajax.quest_ajx import quest_ajx as module

        fake_session = Mock()
        fake_session.execute.return_value.scalar.return_value = None

        app = Flask(__name__)
        with app.test_request_context(method='POST', json={'quizq_id': 9, 'rating': 5}):
            module.g._login_user = SimpleNamespace(id=7)
            with patch.object(module, 'session', fake_session):
                _, status = module.rateq.__wrapped__()

        self.assertEqual(status, 404)
        self.assertIn('quizq.user_id', str(fake_session.execute.call_args[0][0]))
        fake_session.add.assert_not_called()
        fake_session.commit.assert_not_called()

    def test_changed_rating_is_saved(self):
        from repz.ajax.quest_ajx import quest_ajx as module

        existing = SimpleNamespace(rating=2)
        fake_session = Mock()
        fake_session.execute.return_value.scalar.return_value = 42
        fake_session.query.return_value.filter.return_value.first.return_value = existing

        app = Flask(__name__)
        app.secret_key = 'test'
        with app.test_request_context(method='POST', json={'quizq_id': 9, 'rating': 5}):
            module.g._login_user = SimpleNamespace(id=7)
            with patch.object(module, 'session', fake_session):
                module.rateq.__wrapped__()

        self.assertEqual(existing.rating, 5)
        fake_session.commit.assert_called_once()


class TestSaveqRejectedUpload(unittest.TestCase):
    """A rejected upload must leave the question's existing pictures alone."""

    def test_no_picture_is_deleted(self):
        from repz.ajax.quest_ajx import quest_ajx as module

        payload = {'id': 42, 'pics_by_type': {'hint': [], 'answer': [], 'question': []}}
        dropped = SimpleNamespace(pic_type='question_image', pic_string='old.png')
        owned = SimpleNamespace(question_id=42, pics=[dropped])
        fake_session = FakeSession(owned)

        app = Flask(__name__)
        with app.test_request_context(method='POST', data={'question': json.dumps(payload)}):
            with patch.object(module, 'session', fake_session), \
                 patch.object(module, 'current_user', SimpleNamespace(id=7)), \
                 patch.object(module, 'apply_draft'), \
                 patch.object(module, 'save_pictures', side_effect=ValueError('nope')), \
                 patch.object(module, 'delete_pic') as delete_pic:
                _, status = module.saveq.__wrapped__()

        self.assertEqual(status, 400)
        delete_pic.assert_not_called()
        self.assertEqual(fake_session.commits, 0)


class TestAdminOnlyUploads(unittest.TestCase):
    """SVG can carry script, so only admins may upload it."""

    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            UPLOADED_IMAGES_DEST='uploads',
            ALLOWED_EXTENSIONS={'png', 'svg'},
            ADMIN_ONLY_EXTENSIONS={'svg'},
        )

    def _save(self, pics, is_admin):
        from repz.home import form_helpers as module

        files_request = SimpleNamespace(files=MultiDict({'question_image': pics}))
        target = SimpleNamespace(pics=[])

        with self.app.app_context():
            with patch.object(module, 'current_user', SimpleNamespace(is_admin=is_admin)), \
                 patch.object(module, 'get_s3'):
                module.save_pictures(target, files_request)

        return target

    def test_non_admin_svg_is_rejected_before_it_is_saved(self):
        pic = Mock(filename='diagram.svg')
        with self.assertRaises(ValueError):
            self._save([pic], is_admin=False)
        pic.save.assert_not_called()

    def test_admin_svg_is_saved(self):
        pic = Mock(filename='diagram.svg')
        target = self._save([pic], is_admin=True)
        pic.save.assert_called_once()
        self.assertEqual(len(target.pics), 1)

    def test_non_admin_png_is_saved(self):
        pic = Mock(filename='photo.png')
        target = self._save([pic], is_admin=False)
        pic.save.assert_called_once()
        self.assertEqual(len(target.pics), 1)

    def test_one_rejected_file_saves_none_of_the_batch(self):
        png, svg = Mock(filename='photo.png'), Mock(filename='diagram.svg')
        with self.assertRaises(ValueError):
            self._save([png, svg], is_admin=False)
        png.save.assert_not_called()

    def test_bad_filename_is_a_validation_error(self):
        with self.assertRaises(ValueError):
            self._save([Mock(filename='.png')], is_admin=False)

    def test_uploadable_extensions_by_role(self):
        from repz.home.form_validation import uploadable_extensions

        with self.app.app_context():
            self.assertEqual(uploadable_extensions(SimpleNamespace(is_admin=True)), {'png', 'svg'})
            self.assertEqual(uploadable_extensions(SimpleNamespace(is_admin=False)), {'png'})


class TestBlockUserSelfBlock(unittest.TestCase):
    """Users cannot block themselves."""

    def setUp(self):
        self.app = Flask(__name__)
        self.app.config['TESTING'] = True

    def test_blocking_self_is_rejected(self):
        from repz.ajax.user_ajx import user_ajx as module

        with self.app.test_request_context(method='POST', data={'block_user_id': '7'}):
            module.g._login_user = SimpleNamespace(id=7)
            response, status = module.block_user.__wrapped__()
            self.assertEqual(status, 400)


if __name__ == '__main__':
    unittest.main()
