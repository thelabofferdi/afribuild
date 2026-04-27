from pydantic import BaseModel


class UserXpProfileOut(BaseModel):
    total_xp: int
    level: int
    level_name: str
    next_level_xp: int | None
    xp_to_next_level: int | None
    contributions_count: int
    verifications_count: int
    current_streak_days: int
    longest_streak_days: int
    badges: list[dict]


class LeaderboardEntry(BaseModel):
    rank: int
    user_id: str
    xp: int
    level: int
    level_name: str
    contributions_count: int | None = None
    streak_days: int | None = None


class XpTransactionOut(BaseModel):
    id: str
    amount: int
    reason: str
    resource_type: str | None
    resource_id: str | None
    created_at: str


class MissionOut(BaseModel):
    id: str
    title: str
    description: str
    mission_type: str
    target_count: int
    xp_reward: int
    category_filter: str | None
    zone: dict | None
    starts_at: str
    ends_at: str
    user_progress: dict | None = None
