from flask import render_template, url_for, redirect, request, flash
from flask_login import login_user

from app.models import User, db

from . import user_bp

@user_bp.route('/login', methods=['POST', 'GET'])
def login():
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        user = User.query.filter_by(email=email).first()

        if user and user.check_password(password):
            login_user(user, remember=True)  # Use remember=True to persist login
            return redirect(url_for('home'))
        
        flash('Invalid credentials')
        
    return render_template('login.html')
