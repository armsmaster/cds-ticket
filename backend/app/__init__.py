def create_app():
    from .api import create_app as factory
    return factory()
