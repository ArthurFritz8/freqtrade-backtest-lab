"""Inert placeholders for skopt.space names used by old hyperopt declarations."""


class Dimension:
    def __init__(self, *args, **kwargs):
        self.args, self.kwargs = args, kwargs
        self.name = kwargs.get("name")


class Integer(Dimension):
    pass


class Real(Dimension):
    pass


class Categorical(Dimension):
    pass
