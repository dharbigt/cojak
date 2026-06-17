from flask import Blueprint, jsonify

exchange_bp = Blueprint('exchange', __name__)


@exchange_bp.route('/', methods=['GET'])
def exchange():
    """Placeholder exchange endpoint until new mechanics are designed."""
    return jsonify(
        {
            "exchange": {
                "status": "reset",
                "notes": "Gameplay logic removed; ready for new implementation.",
            }
        }
    )
