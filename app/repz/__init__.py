"""Initialize Flask app."""
import logging
import os
from datetime import timedelta
from os import environ

import flask
import flask_login
from flask import Flask, g
from flask_login import LoginManager, current_user
from sqlalchemy import select, update
from sqlalchemy.sql import func

from .flask_util_js import FlaskUtilJs

from .extensions import cache, csrf, sess
from .s3_ext import init_s3

def init_app():
    """Create Flask application."""
    app = Flask(__name__, instance_relative_config=False)

    # login_manager = LoginManager()
    # login_manager.init_app(app)

    # lets you reference url_for in .js files
    fujs = FlaskUtilJs(app)

    from .vite import vite_asset
    app.jinja_env.globals['vite_asset'] = vite_asset

    from .home.form_validation import uploadable_extensions
    app.jinja_env.globals['uploadable_extensions'] = uploadable_extensions

    with app.app_context():

        env = os.getenv('FLASK_ENV', 'production')

        from .configs.config import Config

        # try:
        #     app.config.from_object(Config)
        # except Exception as e:
        #     print(f"Failed to load configuration: {e}")
        #     raise

        # Load the appropriate configuration
        if env == 'development':
            from .configs.dev import DevConfig as Conf
        else:  # Defaults to production
            from .configs.prod import ProdConfig as Conf

        try:
            app.config.from_object(Conf)
        except Exception as e:
            print(f"Failed to load Dev or Prod Configuration: {e}")
            raise

        cache.init_app(app)
        sess.init_app(app)
        # Guards every POST/PUT/PATCH/DELETE and exposes csrf_token() to Jinja.
        csrf.init_app(app)

        if env != 'development':
            from .configs.oidc import OIDCConfig
            from .auth.oidc import register_oidc
            register_oidc(app, OIDCConfig)

            # Initialize image paths
        image_paths = Conf.initialize_image_paths()
        for path in image_paths:
            Config.setup_image_paths(path)

        from .database import session
        from .models import users

        # Blueprints
        # Import parts of our application
        from repz.home.home import home
        # Importing the quiz API attaches its routes to the `home` blueprint.
        from repz.home import quiz_api as _quiz_api  # noqa: F401
        from repz.auth.auth import auth
        from repz.catz.catz import catz
        from repz.ajax.quest_ajx.quest_ajx import quest_ajx
        from repz.ajax.user_ajx.user_ajx import user_ajx
        from repz.ajax.que_ajx.que_ajx import que_ajx
        # Importing the profile module attaches its routes to the
        # `ai` blueprint declared in repz.routes.
        from repz.ai import profile as _ai_profile  # noqa: F401
        from repz.ai import question_generator as _ai_question_generator  # noqa: F401
        from repz.ai import integration as _ai_integration  # noqa: F401
        from repz.ai import ask_ai as _ai_ask_ai  # noqa: F401
        from repz.routes import ai
        from repz.audio.audio import audio  # noqa: F401

        # Register Blueprints
        app.register_blueprint(home)
        app.register_blueprint(auth)
        app.register_blueprint(catz)
        from repz.catz.catz_api import catz_api
        app.register_blueprint(catz_api)
        app.register_blueprint(quest_ajx)
        app.register_blueprint(user_ajx)
        app.register_blueprint(que_ajx)
        app.register_blueprint(ai)
        app.register_blueprint(audio)

        if env == 'development':
            from repz.auth.dev_login import dev_auth
            app.register_blueprint(dev_auth)

        g.user = current_user

        # app.s3 = S3(app) #original
        init_s3(app)

        login_manager = LoginManager(app)
        login_manager.login_view = "dev_auth.dev_login_index" if env == 'development' else "auth.login"

        @login_manager.user_loader
        def load_user(user_id):
            if user_id == 'None':
                current_user = flask_login.AnonymousUserMixin
                return current_user
            stmt = select(users).where(users.id == int(user_id))
            result = session.execute(stmt)
            for user_obj in result.scalars():
                #  Update last login value
                stmt = update(users).where(users.id == int(user_id)).values(last_login=func.now())
                result = session.execute(stmt)
                session.commit()
                return user_obj

        @login_manager.unauthorized_handler
        def unauthorized():
            """Redirect unauthorized users to Login page.

            No flash: login never renders one of our pages, so the message
            would only surface after signing in, when it is already stale.
            """
            return flask.redirect(flask.url_for('auth.login', user=current_user))

        @app.teardown_appcontext
        def shutdown_session(exception=None):
            if exception:
                session.rollback()
            session.remove()

        @app.after_request
        def add_coop_coep_headers(response):
            response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
            response.headers["Cross-Origin-Embedder-Policy"] = "credentialless"
            return response

    return app
