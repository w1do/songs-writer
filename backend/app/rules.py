from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_session
from app.database import get_db
from app.models import Rule
from app.schemas import (
    RULE_CATEGORIES,
    RuleCategoryRead,
    RuleCreate,
    RuleRead,
    RuleUpdate,
)

router = APIRouter(prefix="/rules", dependencies=[Depends(require_session)])


def _get_rule(db: Session, rule_id: int) -> Rule:
    rule = db.get(Rule, rule_id)
    if rule is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Правило не найдено"
        )
    return rule


@router.get("", response_model=list[RuleRead])
def list_rules(db: Session = Depends(get_db)):
    return db.scalars(
        select(Rule).order_by(Rule.category, Rule.position, Rule.id)
    ).all()


@router.get("/categories", response_model=list[RuleCategoryRead])
def list_rule_categories():
    return [
        RuleCategoryRead(key=key, label=label)
        for key, label in RULE_CATEGORIES.items()
    ]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=RuleRead)
def create_rule(body: RuleCreate, db: Session = Depends(get_db)):
    rule = Rule(**body.model_dump())
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return rule


@router.patch("/{rule_id}", response_model=RuleRead)
def update_rule(rule_id: int, body: RuleUpdate, db: Session = Depends(get_db)):
    rule = _get_rule(db, rule_id)
    changes = body.model_dump(exclude_unset=True)
    for field in ("category", "title", "text", "is_active", "is_default", "position"):
        if field in changes and changes[field] is not None:
            setattr(rule, field, changes[field])
    if "source" in changes:
        rule.source = changes["source"]
    db.commit()
    db.refresh(rule)
    return rule


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(rule_id: int, db: Session = Depends(get_db)):
    rule = _get_rule(db, rule_id)
    db.delete(rule)
    db.commit()
