"""Entry point for the public website. See `create_app` for what `hosted` changes."""

from atlas.app import create_app

app = create_app(hosted=True)
