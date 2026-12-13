"""AI Integration page.

Provides API endpoints for retrieving, saving, and testing AI configurations using React.
"""

import logging
from flask import jsonify, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select, delete

from repz.routes import ai
from ..database import session
from ..models import users, UserAIProvider, UserAIIntegration
from .client import (
    completion_for_user,
    AIConfigError,
    provider_base_url,
)
from .profile_forms import PREDEFINED_OPTIONS
from .pricing import price_label


@ai.route("/integration", methods=["GET"])
@login_required
def ai_integration():
    """Redirect to the profile page which now embeds the AI Integration application."""
    from flask import redirect, url_for
    return redirect(url_for("ai.profile"))


@ai.route("/integration/api/config", methods=["GET"])
@login_required
def get_ai_config():
    """API endpoint to get the current user's AI configuration."""
    try:
        user_obj = session.execute(
            select(users).where(users.id == current_user.id)
        ).scalar_one()

        # Load saved providers
        providers_list = []
        for prov in user_obj.ai_providers:
            has_key = bool(prov.api_key)
            masked_key = "••••••••••••••••" if has_key else ""
            providers_list.append({
                "id": prov.id,
                "provider": prov.provider,
                "apiBase": prov.api_base or "",
                "hasKey": has_key,
                "maskedKey": masked_key,
            })

        # Load saved integrations
        integrations_list = []
        for integ in user_obj.ai_integrations:
            integrations_list.append({
                "id": integ.id,
                "modality": integ.modality,
                "provider_id": integ.provider_id,
                "model": integ.model or "",
            })

        prices = {}
        for prov, models in PREDEFINED_OPTIONS.items():
            for m in models:
                if m:
                    price = price_label(m, prov)
                    prices[m] = price
                    prices[m.lower()] = price

        # Ensure any custom configured models also have price entries
        for integ in user_obj.ai_integrations:
            m = integ.model
            if not m or m in prices or m.lower() in prices:
                continue

            prov = integ.provider_relation.provider if integ.provider_relation else None
            price = price_label(m, prov)

            prices[m] = price
            prices[m.lower()] = price

        result_data = {
            "providers": providers_list,
            "integrations": integrations_list,

            "predefinedOptions": PREDEFINED_OPTIONS,
            "modelPrices": prices
        }

        response = jsonify(result_data)
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return response
    except Exception:
        logging.exception("Failed to load AI configuration")
        return jsonify({
            "success": False,
            "error": "Failed to load configuration."
        }), 500


@ai.route("/integration/api/provider", methods=["POST"])
@login_required
def save_ai_provider():
    """API endpoint to save/update a user's AI provider API key and details."""
    data = request.get_json() or {}
    try:
        provider_name = (data.get("provider") or "").strip()
        api_base = (data.get("apiBase") or "").strip() or None
        api_key = (data.get("apiKey") or "").strip()

        if not provider_name:
            return jsonify({"success": False, "error": "Provider name is required"}), 400

        try:
            provider_base_url(provider_name, api_base)
        except AIConfigError as exc:
            return jsonify({"success": False, "error": str(exc)}), 400

        # Check if provider already exists for the user
        prov_obj = next((p for p in current_user.ai_providers if p.provider == provider_name), None)

        if not prov_obj:
            prov_obj = UserAIProvider(
                user_id=current_user.id,
                provider=provider_name,
                api_base=api_base,
            )
            session.add(prov_obj)
        else:
            prov_obj.api_base = api_base

        if api_key:
            prov_obj.api_key = api_key

        session.commit()
        return jsonify({
            "success": True,
            "message": f"Successfully updated credentials for {provider_name.upper()}!"
        })
    except Exception:
        session.rollback()
        logging.exception("Failed to save AI provider")
        return jsonify({
            "success": False,
            "error": "Failed to save provider."
        }), 500


@ai.route("/integration/api/provider/<int:provider_id>", methods=["DELETE"])
@login_required
def delete_ai_provider(provider_id):
    """API endpoint to delete a provider config."""
    try:
        session.execute(
            delete(UserAIProvider).where(
                UserAIProvider.id == provider_id,
                UserAIProvider.user_id == current_user.id
            )
        )
        session.commit()
        return jsonify({
            "success": True,
            "message": "Provider credentials successfully deleted!"
        })
    except Exception:
        session.rollback()
        logging.exception("Failed to delete AI provider")
        return jsonify({
            "success": False,
            "error": "Failed to delete provider."
        }), 500


@ai.route("/integration/api/integration", methods=["POST"])
@login_required
def save_ai_integration():
    """API endpoint to save/update a user's AI integration model & provider mapping for a modality."""
    data = request.get_json() or {}
    try:
        modality = (data.get("modality") or "").strip()
        provider_id = data.get("provider_id")
        model = (data.get("model") or "").strip()

        if not modality:
            return jsonify({"success": False, "error": "Modality is required"}), 400

        if provider_id and not any(p.id == provider_id for p in current_user.ai_providers):
            return jsonify({"success": False, "error": "Provider not found"}), 404

        # Check if configuration already exists for this modality
        integ_obj = next((i for i in current_user.ai_integrations if i.modality == modality), None)

        if not integ_obj:
            integ_obj = UserAIIntegration(
                user_id=current_user.id,
                modality=modality,
            )
            session.add(integ_obj)

        integ_obj.provider_id = provider_id if provider_id else None
        integ_obj.model = model or None

        session.commit()
        return jsonify({
            "success": True,
            "message": f"Successfully saved configuration for {modality.upper()} modality!"
        })
    except Exception:
        session.rollback()
        logging.exception("Failed to save AI integration")
        return jsonify({
            "success": False,
            "error": "Failed to save integration."
        }), 500


@ai.route("/integration/api/integration/<int:integration_id>", methods=["DELETE"])
@login_required
def delete_ai_integration(integration_id):
    """API endpoint to delete a modality integration config."""
    try:
        session.execute(
            delete(UserAIIntegration).where(
                UserAIIntegration.id == integration_id,
                UserAIIntegration.user_id == current_user.id
            )
        )
        session.commit()
        return jsonify({
            "success": True,
            "message": "Modality integration cleared successfully!"
        })
    except Exception:
        session.rollback()
        logging.exception("Failed to clear AI integration")
        return jsonify({
            "success": False,
            "error": "Failed to clear integration."
        }), 500


@ai.route("/integration/api/test", methods=["POST"])
@login_required
def test_ai_completion():
    """API endpoint to test AI completion using user's saved settings."""
    data = request.get_json() or {}
    prompt = (data.get("prompt") or "").strip()
    modality = (data.get("modality") or "text").strip()

    if not prompt:
        return jsonify({"success": False, "error": "Prompt cannot be empty."}), 400

    user_obj = session.execute(
        select(users).where(users.id == current_user.id)
    ).scalar_one()

    try:
        messages = [
            {"role": "system", "content": "You are a helpful assistant validating this AI integration works correctly."},
            {"role": "user", "content": prompt}
        ]

        resp = completion_for_user(user_obj, messages=messages, modality=modality, temperature=0.7)
        content = resp.choices[0].message.content or ""

        return jsonify({
            "success": True,
            "response": content,
            "model_used": resp.model
        })
    except AIConfigError as e:
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception:
        logging.exception("AI integration test failed")
        return jsonify({
            "success": False,
            "error": "The AI provider request failed. Check your API key and model, then try again."
        }), 500



