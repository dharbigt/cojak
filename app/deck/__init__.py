from flask import Blueprint, jsonify

deck_bp = Blueprint('deck', __name__)


@deck_bp.route('/', methods=['GET'])
def deck():
    """Placeholder deck endpoint until gameplay features are rebuilt."""
    return jsonify(
        {
            "deck": {
                "make": "Prototype",
                "model": "TBD",
                "notes": "Deck functionality has been reset for the new repo.",
            }
        }
    )
