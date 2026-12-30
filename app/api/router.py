from fastapi import APIRouter

from app.api.routes import admin, auth, chat, contexts, flags, health, notebooks

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(contexts.router)
api_router.include_router(chat.router)
api_router.include_router(admin.router)
api_router.include_router(flags.router)
api_router.include_router(notebooks.router)
