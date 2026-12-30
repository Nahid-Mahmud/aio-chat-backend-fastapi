from functools import lru_cache
from threading import Lock

from fastembed import TextEmbedding

from app.core.ai_models import EMBEDDING_DIMENSIONS
from app.core.config import get_settings

_model_lock = Lock()


@lru_cache(maxsize=1)
def _load_model() -> TextEmbedding:
    settings = get_settings()
    return TextEmbedding(
        model_name=settings.embedding_model,
        cache_dir=settings.embedding_cache_dir,
    )


def get_embedding_model() -> TextEmbedding:
    with _model_lock:
        return _load_model()


def _to_vector(raw) -> list[float]:
    vector = raw.tolist()
    if len(vector) != EMBEDDING_DIMENSIONS:
        raise RuntimeError(
            f"Embedding model returned {len(vector)} numbers, "
            f"but the database expects {EMBEDDING_DIMENSIONS}."
        )
    return vector


def embed_passages(texts: list[str]) -> list[list[float]]:
    model = get_embedding_model()
    return [_to_vector(v) for v in model.passage_embed(texts, batch_size=32)]


def embed_query(text: str) -> list[float]:
    model = get_embedding_model()
    return _to_vector(next(iter(model.query_embed(text))))
