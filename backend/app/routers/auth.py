import json
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel

from app.database import pool
from app.redis_client import redis_client
from app.schemas import UserCreate, UserOut, Token
from app.auth import hash_password, verify_password, create_access_token

router = APIRouter(prefix="/auth", tags=["Authentication"])

SESSION_TTL_SECONDS = 60 * 60 * 24  


class AutoLoginRequest(BaseModel):
    username: str


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register_user(user: UserCreate):
    hashed_pwd = hash_password(user.password)
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT id FROM users WHERE email = %s OR username = %s;",
                (user.email, user.username)
            )
            if await cur.fetchone():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Username or Email already registered"
                )

            await cur.execute(
                """
                INSERT INTO users (username, email, password_hash)
                VALUES (%s, %s, %s)
                RETURNING id, username, email, created_at;
                """,
                (user.username, user.email, hashed_pwd)
            )
            new_user = await cur.fetchone()
            await conn.commit()
            return new_user


@router.post("/login", response_model=Token)
async def login(form_data: OAuth2PasswordRequestForm = Depends()):
    redis_key = f"user_session:{form_data.username}"
    cached_user_raw = await redis_client.get(redis_key)

    if cached_user_raw:
        cached_user = json.loads(cached_user_raw)
        if not verify_password(form_data.password, cached_user["password_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect username or password",
                headers={"WWW-Authenticate": "Bearer"},
            )
        access_token = create_access_token(data={"sub": str(cached_user["id"])})
        return {"access_token": access_token, "token_type": "bearer"}

    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT * FROM users WHERE username = %s;", (form_data.username,))
            user = await cur.fetchone()

            if not user or not verify_password(form_data.password, user["password_hash"]):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Incorrect username or password",
                    headers={"WWW-Authenticate": "Bearer"},
                )

            await redis_client.set(
                redis_key,
                json.dumps({
                    "id": user["id"],
                    "username": user["username"],
                    "password_hash": user["password_hash"],
                }),
                ex=SESSION_TTL_SECONDS,
            )

            access_token = create_access_token(data={"sub": str(user["id"])})
            return {"access_token": access_token, "token_type": "bearer"}


@router.post("/auto-login", response_model=Token)
async def auto_login(payload: AutoLoginRequest):
    """Bypass password authentication if user logged in within the last 24 hours."""
    redis_key = f"user_session:{payload.username}"
    cached_user_raw = await redis_client.get(redis_key)

    if not cached_user_raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="24-hour session expired. Please log in with your password.",
        )

    cached_user = json.loads(cached_user_raw)
    access_token = create_access_token(data={"sub": str(cached_user["id"])})
    return {"access_token": access_token, "token_type": "bearer"}

@router.post("/logout")
async def logout(payload: AutoLoginRequest):
    redis_key = f"user_session:{payload.username}"
    await redis_client.delete(redis_key)
    return {"message": "Logged out and Redis session cleared"}