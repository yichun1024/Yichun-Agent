"""Idempotent default seed data for local development, demos and tests."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select

from gogo_travel.core.security import hash_password
from gogo_travel.domain.enums import Role
from gogo_travel.domain.models import PolicyRule, UserProfile
from gogo_travel.infrastructure.db import Database
from gogo_travel.infrastructure.repositories import PolicyRepository, UserRepository
from gogo_travel.infrastructure.tables import TravelPolicyRuleTable, UserAccountTable

DEFAULT_USERS: list[dict[str, Any]] = [
    {
        "user_id": "u_admin",
        "username": "admin",
        "password": "admin123",
        "real_name": "系统管理员",
        "role": Role.ADMIN,
        "profile": None,
    },
    {
        "user_id": "u_001",
        "username": "alice",
        "password": "alice123",
        "real_name": "张三",
        "role": Role.USER,
        "profile": UserProfile(
            user_id="u_001",
            base_city="北京",
            level="P7",
            name_pinyin="ZHANG SAN",
            email="zhangsan@example.com",
            chinese_name="张三",
            id_type=0,
            phone="13800000001",
            gender="M",
        ),
    },
    {
        "user_id": "u_002",
        "username": "bob",
        "password": "bob123",
        "real_name": "李四",
        "role": Role.USER,
        "profile": UserProfile(
            user_id="u_002",
            base_city="成都",
            level="P5",
            name_pinyin="LI SI",
            email="lisi@example.com",
            chinese_name="李四",
            id_type=0,
            phone="13800000002",
            gender="F",
        ),
    },
]

# (level_min, level_max, city_tier, flight_class, train_seat_class, hotel_limit, star, meal, transport, threshold, advance_days)
POLICY_ROWS: list[tuple[int, int, str, str, str, int, int, int, int, int, int]] = [
    (5, 6, "一线", "经济舱", "二等座", 600, 4, 100, 80, 2000, 3),
    (5, 6, "新一线", "经济舱", "二等座", 450, 4, 80, 60, 2000, 3),
    (5, 6, "其他", "经济舱", "二等座", 350, 4, 60, 50, 2000, 3),
    (7, 8, "一线", "公务舱", "一等座", 900, 5, 150, 100, 5000, 3),
    (7, 8, "新一线", "公务舱", "一等座", 700, 5, 120, 80, 5000, 3),
    (7, 8, "其他", "公务舱", "一等座", 500, 5, 100, 60, 5000, 3),
    (9, 99, "一线", "头等舱", "商务座", 1200, 5, 200, 150, 10000, 2),
    (9, 99, "新一线", "头等舱", "商务座", 1000, 5, 180, 120, 10000, 2),
    (9, 99, "其他", "头等舱", "商务座", 800, 5, 150, 100, 10000, 2),
]


async def seed_defaults(db: Database) -> None:
    async with db.session() as session:
        account_count = int((await session.execute(select(func.count()).select_from(UserAccountTable))).scalar_one())
        users = UserRepository(session)
        if account_count == 0:
            for item in DEFAULT_USERS:
                await users.create_account(
                    user_id=item["user_id"],
                    username=item["username"],
                    password_hash=hash_password(item["password"]),
                    real_name=item["real_name"],
                    role=item["role"],
                )
                if item["profile"] is not None:
                    await users.upsert_profile(item["profile"])

        rule_count = int((await session.execute(select(func.count()).select_from(TravelPolicyRuleTable))).scalar_one())
        if rule_count == 0:
            policies = PolicyRepository(session)
            for row in POLICY_ROWS:
                await policies.add_rule(
                    PolicyRule(
                        level_min=row[0],
                        level_max=row[1],
                        city_tier=row[2],
                        flight_class=row[3],
                        train_seat_class=row[4],
                        hotel_limit=row[5],
                        hotel_star_limit=row[6],
                        daily_meal_limit=row[7],
                        daily_transport_limit=row[8],
                        approval_threshold=row[9],
                        advance_booking_days=row[10],
                    )
                )
