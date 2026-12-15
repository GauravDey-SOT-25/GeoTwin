import secrets

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings

from app.core.database import get_db
from app.core.security import create_access_token, get_current_user, hash_password, verify_password
from app.models.spatial import User
from app.schemas.schemas import TokenOut, UserLogin, UserOut, UserRegister

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def register_user(payload: UserRegister, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    existing = db.execute(select(User).where(User.email == email)).scalars().first()
    if existing:
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    user = User(
        email=email,
        full_name=payload.full_name.strip(),
        organization=payload.organization.strip() if payload.organization else None,
        role="analyst",
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user)
    return TokenOut(
        access_token=token,
        user=UserOut(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            organization=user.organization,
            role=user.role,
        ),
    )


@router.post("/login", response_model=TokenOut)
def login_user(payload: UserLogin, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.execute(select(User).where(User.email == email)).scalars().first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")

    token = create_access_token(user)
    return TokenOut(
        access_token=token,
        user=UserOut(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            organization=user.organization,
            role=user.role,
        ),
    )


@router.post("/master-session", response_model=TokenOut)
def activate_master_session(db: Session = Depends(get_db)):
    """Activate single-operator Master Admin workspace without login/signup forms."""
    if not get_settings().SINGLE_USER_MODE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Single-user master activation is disabled by server configuration.",
        )

    user = (
        db.execute(
            select(User)
            .where(User.role == "admin", User.is_active.is_(True))
            .order_by(User.created_at.asc())
        )
        .scalars()
        .first()
    )
    if not user:
        user = db.get(User, "00000000-0000-0000-0000-000000000002")
        if user:
            user.role = "admin"
            user.is_active = True
            if not user.password_hash:
                user.password_hash = hash_password(secrets.token_urlsafe(32))
            db.commit()
            db.refresh(user)
        else:
            user = User(
                id="00000000-0000-0000-0000-000000000002",
                email="master@geotwin.local",
                full_name="Master System Operator",
                organization="GeoTwin Master Workspace",
                role="admin",
                password_hash=hash_password(secrets.token_urlsafe(32)),
                is_active=True,
            )
            db.add(user)
            try:
                db.commit()
                db.refresh(user)
            except IntegrityError:
                db.rollback()
                user = (
                    db.execute(
                        select(User)
                        .where(User.role == "admin", User.is_active.is_(True))
                        .order_by(User.created_at.asc())
                    )
                    .scalars()
                    .first()
                )
                if not user:
                    raise HTTPException(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        detail="Unable to activate master operator account",
                    )

    token = create_access_token(user)
    return TokenOut(
        access_token=token,
        user=UserOut(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            organization=user.organization,
            role=user.role,
        ),
    )


@router.get("/me", response_model=UserOut)
def get_me(user: User = Depends(get_current_user)):
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        organization=user.organization,
        role=user.role,
    )
