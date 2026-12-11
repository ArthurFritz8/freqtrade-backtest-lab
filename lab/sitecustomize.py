"""Compatibility for old community strategies in the isolated lab (ADR-359).

Old strategies use names that numpy 2 and pandas 2 removed. These aliases
restore them for the backtests only; no strategy file is modified.
"""

try:
    import numpy as _np

    for _old, _new in (
        ("NaN", "nan"),
        ("NAN", "nan"),
        ("Inf", "inf"),
        ("PINF", "inf"),
        ("Infinity", "inf"),
        ("float_", "float64"),
        ("bool8", "bool_"),
        ("product", "prod"),
        ("cumproduct", "cumprod"),
        ("round_", "round"),
        ("alltrue", "all"),
        ("sometrue", "any"),
    ):
        if not hasattr(_np, _old) and hasattr(_np, _new):
            setattr(_np, _old, getattr(_np, _new))
    if not hasattr(_np, "NINF"):
        _np.NINF = -_np.inf
except Exception:
    pass

try:
    import math as _math

    import numpy.lib as _nplib

    if not hasattr(_nplib, "math"):
        _nplib.math = _math  # old strategies do "from numpy.lib import math"
except Exception:
    pass

try:
    import pandas as _pd

    def _wrap(cls):
        original = cls.fillna

        def fillna(self, value=None, *args, method=None, **kwargs):
            if method in ("ffill", "pad"):
                return self.ffill(
                    **{
                        k: v
                        for k, v in kwargs.items()
                        if k in ("axis", "inplace", "limit")
                    }
                )
            if method in ("bfill", "backfill"):
                return self.bfill(
                    **{
                        k: v
                        for k, v in kwargs.items()
                        if k in ("axis", "inplace", "limit")
                    }
                )
            return original(self, value, *args, **kwargs)

        cls.fillna = fillna

    # Only where pandas dropped fillna(method=); older pandas implements
    # ffill() through fillna(method=...) and the wrap would loop (ADR-361).
    if int(_pd.__version__.split(".")[0]) >= 3:
        _wrap(_pd.DataFrame)
        _wrap(_pd.Series)
except Exception:
    pass


# Old strategies import the parameter classes from freqtrade.strategy.hyper;
# newer Freqtrade keeps them only in freqtrade.strategy.parameters. Add the
# names to hyper when it is first imported (ADR-359).
try:
    import importlib.abc as _abc
    import importlib.util as _util
    import sys as _sys

    class _HyperAliases(_abc.MetaPathFinder):
        def find_spec(self, name, path, target=None):
            if name != "freqtrade.strategy.hyper":
                return None
            _sys.meta_path.remove(self)
            spec = _util.find_spec(name)
            if spec is None or spec.loader is None:
                return spec
            original = spec.loader.exec_module

            def exec_module(module):
                original(module)
                from freqtrade.strategy import parameters as _p

                for _n in (
                    "IntParameter",
                    "RealParameter",
                    "BooleanParameter",
                    "DecimalParameter",
                    "CategoricalParameter",
                    "BaseParameter",
                    "NumericParameter",
                ):
                    if hasattr(_p, _n) and not hasattr(module, _n):
                        setattr(module, _n, getattr(_p, _n))

            spec.loader.exec_module = exec_module
            return spec

    _sys.meta_path.insert(0, _HyperAliases())
except Exception:
    pass


# numpy 2 refuses np.where(cond, "texto", np.nan); numpy 1 accepted it. Old
# strategies label trends that way, so fall back to an object array, which
# compares the same ("up" == "up", nan never equal) (ADR-359).
try:
    import numpy as _np2

    _where = _np2.where
    _promotion = getattr(
        getattr(_np2, "exceptions", _np2), "DTypePromotionError", TypeError
    )

    def where(*args, **kwargs):
        try:
            return _where(*args, **kwargs)
        except _promotion:
            if len(args) != 3:
                raise
            return _where(
                args[0],
                _np2.asarray(args[1], dtype=object),
                _np2.asarray(args[2], dtype=object),
            )

    where.__doc__ = _where.__doc__
    _np2.where = where
except Exception:
    pass


# pandas 3 refuses to write 1 into a True/False column; pandas 1 and 2 widened
# the column (bool to int or object) and went on. Old strategies rely on that,
# so restore the old widening (ADR-359).
try:
    import inspect as _inspect

    from pandas.core.internals import blocks as _blocks

    _coerce = _blocks.Block.coerce_to_target_dtype

    def coerce_to_target_dtype(self, other, raise_on_upcast=False):
        return _coerce(self, other, raise_on_upcast=False)

    # Older pandas has no raise_on_upcast and already widens (ADR-361).
    if "raise_on_upcast" in _inspect.signature(_coerce).parameters:
        _blocks.Block.coerce_to_target_dtype = coerce_to_target_dtype
except Exception:
    pass


# numpy 2 renamed numpy.lib.function_base to a private module (ADR-359).
try:
    import sys as _sys2

    import numpy.lib._function_base_impl as _fb

    _sys2.modules.setdefault("numpy.lib.function_base", _fb)
except Exception:
    pass


# pandas 3 stores text in a strict "str" type that refuses numbers; pandas 2
# used plain objects, which old strategies rely on (ADR-359).
try:
    import warnings as _warnings

    import pandas as _pd3

    with _warnings.catch_warnings():
        _warnings.simplefilter("ignore")
        _pd3.set_option("future.infer_string", False)
except Exception:
    pass


# Old strategies give CategoricalParameter a dict_keys view, which the new
# Freqtrade deep-copies and Python cannot pickle; turn it into a list (ADR-359).
try:
    import importlib.abc as _abc2
    import importlib.util as _util2
    import sys as _sys3

    class _CategoricalLists(_abc2.MetaPathFinder):
        def find_spec(self, name, path, target=None):
            if name != "freqtrade.strategy.parameters":
                return None
            _sys3.meta_path.remove(self)
            spec = _util2.find_spec(name)
            if spec is None or spec.loader is None:
                return spec
            original = spec.loader.exec_module

            def exec_module(module):
                original(module)
                cls = module.CategoricalParameter
                init = cls.__init__

                def __init__(self, categories, *args, **kwargs):
                    if not isinstance(categories, (list, tuple)):
                        categories = list(categories)
                    init(self, categories, *args, **kwargs)

                cls.__init__ = __init__

            spec.loader.exec_module = exec_module
            return spec

    _sys3.meta_path.insert(0, _CategoricalLists())
except Exception:
    pass


# Old strategies call self.min_roi_reached_entry(trade_dur) with the duration
# alone; newer Freqtrade expects (trade, trade_dur, current_time). Accept the
# old form and answer from the ROI table, as the old version did (ADR-359).
try:
    import importlib.abc as _abc3
    import importlib.util as _util3
    import sys as _sys4

    class _OldRoiCall(_abc3.MetaPathFinder):
        def find_spec(self, name, path, target=None):
            if name != "freqtrade.strategy.interface":
                return None
            _sys4.meta_path.remove(self)
            spec = _util3.find_spec(name)
            if spec is None or spec.loader is None:
                return spec
            original = spec.loader.exec_module

            def exec_module(module):
                original(module)
                cls = module.IStrategy
                new = cls.min_roi_reached_entry

                def min_roi_reached_entry(self, *args, **kwargs):
                    if (
                        len(args) == 1
                        and not kwargs
                        and isinstance(args[0], (int, float))
                    ):
                        roi_list = [x for x in self.minimal_roi if x <= args[0]]
                        if not roi_list:
                            return None, None
                        entry = max(roi_list)
                        return entry, self.minimal_roi[entry]
                    return new(self, *args, **kwargs)

                cls.min_roi_reached_entry = min_roi_reached_entry

            spec.loader.exec_module = exec_module
            return spec

    _sys4.meta_path.insert(0, _OldRoiCall())
except Exception:
    pass


# Sandbox without network (ADR-361): when FT_MARKETS_FILE is set, the
# exchange market list comes from a file saved once outside the sandbox,
# instead of the exchange API. Without the variable nothing changes.
try:
    import os as _os5

    if _os5.environ.get("FT_MARKETS_FILE"):
        import importlib.abc as _abc5
        import importlib.util as _util5
        import json as _json5
        import sys as _sys5

        class _OfflineMarkets(_abc5.MetaPathFinder):
            def find_spec(self, name, path, target=None):
                if name != "freqtrade.exchange.exchange":
                    return None
                _sys5.meta_path.remove(self)
                spec = _util5.find_spec(name)
                if spec is None or spec.loader is None:
                    return spec
                original = spec.loader.exec_module

                def exec_module(module):
                    original(module)
                    path = _os5.environ["FT_MARKETS_FILE"]
                    with open(path, encoding="utf-8") as handle:
                        markets = _json5.load(handle)

                    async def _api_reload_markets(self, reload=False):
                        self._api_async.set_markets(markets)

                    module.Exchange._api_reload_markets = _api_reload_markets

                spec.loader.exec_module = exec_module
                return spec

        _sys5.meta_path.insert(0, _OfflineMarkets())
except Exception:
    pass


# Same offline market list one level lower, in ccxt itself, so it also works
# with old Freqtrade versions run for old strategies (ADR-361).
try:
    import os as _os6

    if _os6.environ.get("FT_MARKETS_FILE"):
        import importlib.abc as _abc6
        import importlib.util as _util6
        import json as _json6
        import sys as _sys6

        def _offline_markets():
            with open(_os6.environ["FT_MARKETS_FILE"], encoding="utf-8") as handle:
                return _json6.load(handle)

        class _OfflineCcxt(_abc6.MetaPathFinder):
            targets = {"ccxt.base.exchange", "ccxt.async_support.base.exchange"}

            def find_spec(self, name, path, target=None):
                if name not in self.targets:
                    return None
                self.targets.discard(name)
                if not self.targets:
                    _sys6.meta_path.remove(self)
                spec = _util6.find_spec(name)
                if spec is None or spec.loader is None:
                    return spec
                original = spec.loader.exec_module
                is_async = name.startswith("ccxt.async_support")

                def exec_module(module):
                    original(module)
                    if is_async:

                        async def load_markets(self, reload=False, params=None):
                            return self.set_markets(_offline_markets())

                    else:

                        def load_markets(self, reload=False, params=None):
                            return self.set_markets(_offline_markets())

                    module.Exchange.load_markets = load_markets

                spec.loader.exec_module = exec_module
                return spec

        _sys6.meta_path.insert(0, _OfflineCcxt())
except Exception:
    pass
