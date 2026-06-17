from flask import Blueprint, Flask, render_template, jsonify
from flask_login import current_user

# Create the blueprint
user_bp = Blueprint('user', __name__)

# Import all route files so the routes are registered
from .register import *
from .login import *
from .logout import *

@user_bp.route('/', methods=['POST', 'GET'])
def user():
    if current_user.is_authenticated:
        # Extract attributes to a dictionary
        user_data = {
            'id': current_user.id,
            'username': current_user.username,
            'email': current_user.email,
            'current_place_id': current_user.current_place_id
        }
        return jsonify(user_data)        
    else:
        return jsonify({})
