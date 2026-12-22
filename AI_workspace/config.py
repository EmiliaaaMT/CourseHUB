"""CourseHUB 课程实验的默认全局配置。"""
MIN_TERM_CREDITS = 15
NO_MINIMUM_TERMS = (7, 8)
MAX_TERM_CREDITS = 35
GRADUATION_MIN_CREDITS = 143
MIN_PASSWORD_LENGTH = 4

# 项目开发团队信息（用于登录页展示）
TEAM_MEMBERS = (
    ("余盛超", "1025004021"),
    ("王梦硕", "1025004046"),
    ("邹浩亮", "1025004016"),
)

CATEGORY_MIN_CREDITS = {
    "通识必修": 38,
    "通识选修": 9,
    "学科基础": 22.5,
    "专业必修": 44,
    "专业选修": 23.5,
    "个性课程": 6,
}
