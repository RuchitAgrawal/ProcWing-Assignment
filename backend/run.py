import os

from waitress import serve

from app.web import configure, create_app

if __name__ == "__main__":
    app = create_app(configure(), worker=True)
    serve(app, host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "3000")))
