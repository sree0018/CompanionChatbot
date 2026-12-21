"""Entry point.

  Local dev:   python app.py            (Flask's built-in dev server)
  Production:  gunicorn "app:app"       (see deploy/gunicorn.conf.py)
"""
from companion import create_app

app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
