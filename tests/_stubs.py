"""Make the project importable without Streamlit/dotenv installed (tests run offline)."""
import functools, sys, types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def stub_streamlit():
    try:
        import streamlit  # noqa: F401
        return
    except Exception:
        pass
    st = types.ModuleType("streamlit")
    def _cache(*a, **k):
        return functools.cache(a[0]) if a and callable(a[0]) and not k else (lambda f: functools.cache(f))
    st.cache_data = _cache; st.cache_resource = _cache
    sys.modules["streamlit"] = st
    if "dotenv" not in sys.modules:
        try:
            import dotenv  # noqa: F401
        except Exception:
            d = types.ModuleType("dotenv"); d.load_dotenv = lambda *a, **k: None
            sys.modules["dotenv"] = d


stub_streamlit()
