"""只保存直接依赖。间接先修与后修使用递归查询，允许同修的课程始终按方向检查。"""


class GraduationError(ValueError):
    """退选将破坏同修要求或无法按期完成必修。"""


def related(db, code, reverse=False, direct=False):
    src, dst = ("prerequisite_id","course_id") if reverse else ("course_id","prerequisite_id")
    sql = f"SELECT {dst} FROM prerequisites WHERE {src}=?"
    if not direct:
        sql = f"""WITH RECURSIVE links(id) AS ({sql} UNION
                 SELECT p.{dst} FROM prerequisites p JOIN links ON p.{src}=links.id)
                 SELECT id FROM links"""
    return {r[0] for r in db.execute(sql,(code,))}


def passed(db, student, before_term=None):
    """指定学期时只取此前已通过课程。"""
    return {r[0] for r in db.execute("""
        SELECT course_id FROM academic_records WHERE student_id=? AND passed=1
        AND (? IS NULL OR semester_id < ?)""", (student, before_term, before_term))}


def check_prerequisites(db, student, target, selected):
    term = target.semester_id
    done = passed(db, student, term)
    completed = passed(db, student, term + 1)
    if target.course_id in completed:
        return False, "课程已修完"
    same_term = {t.course_id for t in selected if t.semester_id == target.semester_id}
    missing = []
    for code, name, concurrent in db.execute("""
        SELECT p.prerequisite_id, c.course_name, a.course_id IS NOT NULL
        FROM prerequisites p JOIN courses c ON c.course_id=p.prerequisite_id
        LEFT JOIN concurrent_allowed a ON a.course_id=p.course_id AND a.prerequisite_id=p.prerequisite_id
        WHERE p.course_id=? ORDER BY p.prerequisite_id
    """, (target.course_id,)):
        if code not in done and not (concurrent and (code in same_term or code in completed)):
            missing.append(name + ("（可同修）" if concurrent else ""))
    if missing:
        return False, "未满足先修课程 " + "、".join(missing)
    return True, ""


def guard_drop(db, student, code, term, mode):
    """按已公布的后续开课学期计算最早可完成学期。"""
    done = passed(db, student, term + 1)
    if code in done:
        return
    if db.execute("""SELECT 1 FROM enrollments e JOIN concurrent_allowed a USING(course_id)
        WHERE student_id=? AND semester_id=? AND mode=? AND status='selected' AND prerequisite_id=?""",
        (student,term,mode,code)).fetchone():
        raise GraduationError("请先退选依赖本课程的同修课程")
    required = {r[0] for r in db.execute("""SELECT p.course_id FROM plan_courses p
        JOIN students s USING(plan_id) WHERE s.student_id=? AND p.is_required=1""",(student,))}
    needs = (({code} | related(db, code, reverse=True)) & required) - done
    if not needs:
        return
    earliest = dict.fromkeys(done,0)
    # 当前仍在修的其他课程可在本学期末通过。不能假设学生能回到过去补课。
    for row in db.execute("""SELECT course_id FROM enrollments WHERE student_id=? AND
            semester_id=? AND mode=? AND status='selected' AND course_id<>?""",(student,term,mode,code)):
        earliest.setdefault(row[0],term)

    def finish(cid):
        if cid in earliest:
            return earliest[cid]
        earliest[cid] = 9
        same = {r[0] for r in db.execute("SELECT prerequisite_id FROM concurrent_allowed WHERE course_id=?",(cid,))}
        after = max([finish(p) - int(p in same) for p in related(db,cid,direct=True)] or [0])
        earliest[cid] = db.execute("""SELECT min(semester_id) FROM teaching_classes
            WHERE course_id=? AND semester_id>? AND status IN ('开放','已开放','open')""",
            (cid,max(after,term))).fetchone()[0] or 9
        return earliest[cid]

    for cid in sorted(needs):
        if finish(cid)>8:
            raise GraduationError(f"按已公布的教学班，退选后无法在第八学期结束前完成必修课 {cid} 及先修链，请先安排后续教学班。")
