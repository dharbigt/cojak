from flask import request, jsonify, redirect, url_for, render_template, flash
from flask_login import current_user
from app.models import User, db
from . import user_bp
from .. import bcrypt

@user_bp.route('/register', methods=['GET', 'POST'])
def register():
    # Check if the user is already logged in
    if current_user.is_authenticated:
        # If user is logged in, redirect them to another page (e.g., the dashboard)
        return redirect(url_for('user.dashboard'))

    if request.method == 'POST':
        # Get form data from a POST request
        email = request.form.get('email')
        password = request.form.get('password')

        # Validate the input
        if not email or not password:
            return jsonify({"error": "Email and password are required"}), 400

        # Check if the email already exists
        if User.query.filter_by(email=email).first() is not None:
            return jsonify({"error": "Email already registered"}), 409

        # Hash the password using Flask-Bcrypt
        hashed_password = bcrypt.generate_password_hash(password).decode('utf-8')

        # Create a new user instance
        new_user = User(email=email, password=hashed_password)

        # Save the user to the database using SQLAlchemy
        db.session.add(new_user)
        db.session.commit()

        flash('Registration successful! You can now log in.', 'success')
        return redirect(url_for('user.login'))

    return render_template('register.html')
