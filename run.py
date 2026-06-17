import os
import sys
import logging

logging.basicConfig(
    level=logging.DEBUG,
    stream=sys.stdout,
    format='%(asctime)s %(levelname)s %(name)s: %(message)s'
)

if os.environ.get('DUMMY_MODE'):
    from werkzeug.serving import run_simple
    from werkzeug.wrappers import Request, Response

    def dummy_app(environ, start_response):
        resp = Response('<h1>OK</h1><p>Proxy is working. DUMMY_MODE active.</p>',
                        status=200, content_type='text/html')
        return resp(environ, start_response)

    if __name__ == '__main__':
        logging.getLogger(__name__).info('Starting in DUMMY_MODE on 0.0.0.0:5000')
        run_simple('0.0.0.0', 5000, dummy_app, use_reloader=False, threaded=True)

else:
    from app import create_app, db

    app = create_app()

    if __name__ == '__main__':
        with app.app_context():
            db.create_all()
        app.run(
            debug=True,
            host='0.0.0.0',
            port=5000,
            use_reloader=False,   # reloader watches all files incl. the 113MB db → causes restarts/hangs
            threaded=True,
        )
