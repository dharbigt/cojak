from flask import redirect, url_for, flash
from flask_login import logout_user, login_required
from . import user_bp

@user_bp.route('/logout')
@login_required  # Ensure the user is logged in before they can log out
def logout():
    logout_user()  # Log the user out and remove session data
    flash('You have been logged out successfully.', 'success')  # Optional flash message
    return redirect(url_for('user.login'))  # Redirect to the login page (or any other page)
