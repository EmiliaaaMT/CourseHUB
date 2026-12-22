-- CourseHUB SQLite 数据库表结构
-- 兼容多程序实例共享访问（WAL + 外键约束 + 参数化查询）

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    user_id       TEXT PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    name          TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('student', 'teacher', 'admin')),
    department    TEXT NOT NULL DEFAULT '',
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS training_plans (
    plan_id     TEXT PRIMARY KEY,
    plan_name   TEXT NOT NULL,
    major       TEXT NOT NULL,
    version     TEXT NOT NULL DEFAULT '2024',
    min_credits REAL NOT NULL DEFAULT 143.0,
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS students (
    student_id     TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL UNIQUE,
    major          TEXT NOT NULL DEFAULT '地理信息科学',
    class_name     TEXT NOT NULL DEFAULT '',
    grade          TEXT NOT NULL DEFAULT '',
    plan_id        TEXT NOT NULL DEFAULT 'GIS_2024',
    is_team_member INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE,
    FOREIGN KEY (plan_id) REFERENCES training_plans (plan_id)
);

CREATE TABLE IF NOT EXISTS teachers (
    teacher_id TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL UNIQUE,
    department TEXT NOT NULL DEFAULT '资源与环境工程学院',
    title      TEXT NOT NULL DEFAULT '',
    email      TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS administrators (
    admin_id   TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL UNIQUE,
    department TEXT NOT NULL DEFAULT '教务处',
    position   TEXT NOT NULL DEFAULT '教务管理员',
    FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS courses (
    course_id            TEXT PRIMARY KEY,
    course_name          TEXT NOT NULL,
    english_name         TEXT NOT NULL DEFAULT '',
    category             TEXT NOT NULL,
    department           TEXT NOT NULL DEFAULT '资源与环境工程学院',
    credits              REAL NOT NULL DEFAULT 0.0 CHECK (credits >= 0),
    total_hours          REAL NOT NULL DEFAULT 0.0,
    theory_hours         REAL NOT NULL DEFAULT 0.0,
    experiment_hours     REAL NOT NULL DEFAULT 0.0,
    computer_hours       REAL NOT NULL DEFAULT 0.0,
    practice_hours       REAL NOT NULL DEFAULT 0.0,
    recommended_semester INTEGER NOT NULL DEFAULT 1 CHECK (recommended_semester BETWEEN 1 AND 8),
    min_semester         INTEGER NOT NULL DEFAULT 1 CHECK (min_semester BETWEEN 1 AND 8),
    assessment_type      TEXT NOT NULL DEFAULT '考试',
    description          TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS plan_courses (
    plan_id              TEXT NOT NULL,
    course_id            TEXT NOT NULL,
    recommended_semester INTEGER NOT NULL DEFAULT 1 CHECK (recommended_semester BETWEEN 1 AND 8),
    min_semester         INTEGER NOT NULL DEFAULT 1 CHECK (min_semester BETWEEN 1 AND 8),
    is_required          INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (plan_id, course_id),
    FOREIGN KEY (plan_id) REFERENCES training_plans (plan_id) ON DELETE CASCADE,
    FOREIGN KEY (course_id) REFERENCES courses (course_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS prerequisites (
    course_id            TEXT NOT NULL,
    prerequisite_id      TEXT NOT NULL,
    PRIMARY KEY (course_id, prerequisite_id),
    CHECK (course_id <> prerequisite_id),
    FOREIGN KEY (course_id) REFERENCES courses (course_id) ON DELETE CASCADE,
    FOREIGN KEY (prerequisite_id) REFERENCES courses (course_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS semesters (
    semester_id INTEGER PRIMARY KEY CHECK (semester_id BETWEEN 1 AND 8),
    name        TEXT NOT NULL,
    start_time  TEXT NOT NULL,
    end_time    TEXT NOT NULL,
    is_open     INTEGER NOT NULL DEFAULT 0 CHECK (is_open IN (0, 1)),
    min_credits REAL NOT NULL DEFAULT 15.0,
    max_credits REAL NOT NULL DEFAULT 35.0
);

CREATE TABLE IF NOT EXISTS teaching_classes (
    class_id     TEXT PRIMARY KEY,
    course_id    TEXT NOT NULL,
    teacher_id   TEXT NOT NULL,
    semester_id  INTEGER NOT NULL,
    class_number TEXT NOT NULL,
    class_name   TEXT NOT NULL DEFAULT '',
    capacity     INTEGER NOT NULL DEFAULT 60 CHECK (capacity >= 1),
    target_major TEXT NOT NULL DEFAULT '地理信息科学',
    target_grade TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT '开放',
    UNIQUE (course_id, semester_id, class_number),
    FOREIGN KEY (course_id) REFERENCES courses (course_id) ON DELETE CASCADE,
    FOREIGN KEY (teacher_id) REFERENCES teachers (teacher_id) ON DELETE RESTRICT,
    FOREIGN KEY (semester_id) REFERENCES semesters (semester_id)
);

CREATE TABLE IF NOT EXISTS schedules (
    schedule_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    class_id      TEXT NOT NULL,
    weekday       INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    start_period  INTEGER NOT NULL CHECK (start_period BETWEEN 1 AND 12),
    end_period    INTEGER NOT NULL CHECK (end_period BETWEEN 1 AND 12),
    classroom     TEXT NOT NULL,
    teaching_type TEXT NOT NULL DEFAULT '理论课',
    CHECK (start_period <= end_period),
    FOREIGN KEY (class_id) REFERENCES teaching_classes (class_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS enrollments (
    enrollment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id    TEXT NOT NULL,
    class_id      TEXT NOT NULL,
    course_id     TEXT NOT NULL,
    semester_id   INTEGER NOT NULL,
    mode          TEXT NOT NULL CHECK (mode IN ('mock', 'formal')),
    status        TEXT NOT NULL DEFAULT 'selected' CHECK (status IN ('selected', 'dropped')),
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (student_id) REFERENCES students (student_id) ON DELETE CASCADE,
    FOREIGN KEY (class_id) REFERENCES teaching_classes (class_id) ON DELETE CASCADE,
    FOREIGN KEY (course_id) REFERENCES courses (course_id) ON DELETE CASCADE,
    FOREIGN KEY (semester_id) REFERENCES semesters (semester_id)
);

-- 防止同一学生在同模式、同学期重复有效选择同一课程或同一教学班
CREATE UNIQUE INDEX IF NOT EXISTS idx_enrollments_active_class
    ON enrollments (student_id, class_id, mode)
    WHERE status = 'selected';

CREATE UNIQUE INDEX IF NOT EXISTS idx_enrollments_active_course
    ON enrollments (student_id, course_id, semester_id, mode)
    WHERE status = 'selected';

CREATE INDEX IF NOT EXISTS idx_enrollments_lookup
    ON enrollments (student_id, semester_id, mode, status);

CREATE INDEX IF NOT EXISTS idx_enrollments_class_lookup
    ON enrollments (class_id, mode, status);

CREATE INDEX IF NOT EXISTS idx_schedules_class
    ON schedules (class_id);

CREATE INDEX IF NOT EXISTS idx_teaching_classes_semester
    ON teaching_classes (semester_id, teacher_id);

CREATE TABLE IF NOT EXISTS academic_records (
    record_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id  TEXT NOT NULL,
    course_id   TEXT NOT NULL,
    semester_id INTEGER NOT NULL,
    score       REAL,
    passed      INTEGER NOT NULL DEFAULT 1 CHECK (passed IN (0, 1)),
    UNIQUE (student_id, course_id, semester_id),
    FOREIGN KEY (student_id) REFERENCES students (student_id) ON DELETE CASCADE,
    FOREIGN KEY (course_id) REFERENCES courses (course_id) ON DELETE CASCADE,
    FOREIGN KEY (semester_id) REFERENCES semesters (semester_id)
);

CREATE TABLE IF NOT EXISTS system_rules (
    rule_key    TEXT PRIMARY KEY,
    rule_value  TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT ''
);

-- 专业课沿用 plan_courses，公共课程来源独立保存
CREATE TABLE IF NOT EXISTS public_sources (
    course_id TEXT PRIMARY KEY REFERENCES courses(course_id) ON DELETE CASCADE,
    classification TEXT NOT NULL, basis TEXT, source_row INTEGER
);
CREATE TABLE IF NOT EXISTS student_terms (
    student_id TEXT PRIMARY KEY REFERENCES students(student_id) ON DELETE CASCADE,
    current_term INTEGER NOT NULL REFERENCES semesters(semester_id)
);
CREATE TABLE IF NOT EXISTS seed_versions (version TEXT PRIMARY KEY);

CREATE TABLE IF NOT EXISTS concurrent_allowed (
    course_id TEXT NOT NULL, prerequisite_id TEXT NOT NULL,
    PRIMARY KEY(course_id,prerequisite_id),
    FOREIGN KEY(course_id,prerequisite_id) REFERENCES prerequisites(course_id,prerequisite_id) ON DELETE CASCADE
);

-- 管理员移除后重新添加该先修要求时仍允许同修。
CREATE TRIGGER IF NOT EXISTS physics_concurrent AFTER INSERT ON prerequisites
WHEN NEW.course_id='10153113042' AND NEW.prerequisite_id='10153121060'
BEGIN
    INSERT OR IGNORE INTO concurrent_allowed VALUES(NEW.course_id, NEW.prerequisite_id);
END;

CREATE TRIGGER IF NOT EXISTS engineering_concurrent AFTER INSERT ON prerequisites
WHEN NEW.course_id='10104112033' AND NEW.prerequisite_id='10105111002'
BEGIN
    INSERT OR IGNORE INTO concurrent_allowed VALUES(NEW.course_id, NEW.prerequisite_id);
END;

-- 正式选课仍逐门生效。确认表示学生已核对整学期学分。
CREATE TABLE IF NOT EXISTS semester_confirmations (
    student_id TEXT NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    semester_id INTEGER NOT NULL REFERENCES semesters(semester_id),
    confirmed_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY(student_id,semester_id)
);
CREATE TRIGGER IF NOT EXISTS confirm_on_select AFTER INSERT ON enrollments
WHEN NEW.mode='formal'
BEGIN
    DELETE FROM semester_confirmations WHERE student_id=NEW.student_id AND semester_id=NEW.semester_id;
END;
CREATE TRIGGER IF NOT EXISTS confirm_on_drop AFTER UPDATE OF status ON enrollments
WHEN OLD.mode='formal' AND NEW.status<>OLD.status
BEGIN
    DELETE FROM semester_confirmations WHERE student_id=OLD.student_id AND semester_id=OLD.semester_id;
END;
CREATE TRIGGER IF NOT EXISTS confirm_on_delete AFTER DELETE ON enrollments
WHEN OLD.mode='formal'
BEGIN
    DELETE FROM semester_confirmations WHERE student_id=OLD.student_id AND semester_id=OLD.semester_id;
END;

-- 只有本轮自助注册或由管理员新建的学生参与演示，旧库学生不自动加入。
CREATE TABLE IF NOT EXISTS demo_students (
    student_id TEXT PRIMARY KEY REFERENCES students(student_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS semester_results (
    student_id TEXT NOT NULL REFERENCES demo_students(student_id) ON DELETE CASCADE,
    semester_id INTEGER NOT NULL REFERENCES semesters(semester_id),
    settled INTEGER NOT NULL CHECK (settled IN (0,1)),
    credits REAL NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(student_id, semester_id)
);
