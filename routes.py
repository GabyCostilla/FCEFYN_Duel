from flask import Blueprint, request, jsonify, render_template
from app import db
from models import User, StudySession, ActiveTimer, Goal, Bet, UserBadge, TimeCapsule, Subject, SubjectPrereq
from datetime import datetime, date, timedelta
from collections import defaultdict
import calendar
from titles import TITLE_RULES, DEFAULT_TITLE
import re
import unicodedata

main = Blueprint('main', __name__)

# ── Badge definitions ─────────────────────────────────
BADGES = {
    'first_session':  {'label': 'Primera sesión',       'icon': '🎯'},
    'streak_3':       {'label': '3 días seguidos',       'icon': '🔥'},
    'streak_7':       {'label': '7 días seguidos',       'icon': '⚡'},
    'streak_30':      {'label': '30 días seguidos',      'icon': '🏅'},
    'week_10h':       {'label': '10 hs en una semana',   'icon': '📚'},
    'week_20h':       {'label': '20 hs en una semana',   'icon': '🚀'},
    'total_50h':      {'label': '50 hs totales',         'icon': '💎'},
    'total_100h':     {'label': '100 hs totales',        'icon': '👑'},
    'sessions_10':    {'label': '10 sesiones',           'icon': '✅'},
    'sessions_50':    {'label': '50 sesiones',           'icon': '🌟'},
    'early_bird':     {'label': 'Madrugador (5 antes de las 7)',        'icon': '🌅'},
    'night_owl':      {'label': 'Noctámbulo (5 de noche)',              'icon': '🦉'},
    'marathon':       {'label': 'Maratonista (sesión de 4 hs)',         'icon': '🏃'},
    'weekend_warrior':{'label': 'Guerrero de finde (2 hs sáb y dom)',   'icon': '⚔️'},
    'multi_subject':  {'label': 'Multimateria (5 en una semana)',       'icon': '🧠'},
    'comeback':       {'label': 'El regreso (tras 7 días sin estudiar)','icon': '↩️'},
}

def check_and_award_badges(user):
    earned = {b.badge_key for b in user.badges}
    new_badges = []
    completed = [s for s in user.sessions if s.ended_at]
    total_secs = sum(s.duration_seconds for s in completed)

    def award(key):
        if key not in earned:
            db.session.add(UserBadge(user_id=user.id, badge_key=key))
            new_badges.append(key)

    if len(completed) >= 1:    award('first_session')
    if len(completed) >= 10:   award('sessions_10')
    if len(completed) >= 50:   award('sessions_50')
    if total_secs >= 50*3600:  award('total_50h')
    if total_secs >= 100*3600: award('total_100h')

    week_start = date.today() - timedelta(days=date.today().weekday())
    week_secs = sum(s.duration_seconds for s in completed
                    if s.started_at.date() >= week_start)
    if week_secs >= 10*3600: award('week_10h')
    if week_secs >= 20*3600: award('week_20h')

    study_days = sorted({s.started_at.date() for s in completed}, reverse=True)
    streak = 0
    if study_days:
        check = date.today()
        for d in study_days:
            if d == check or d == check - timedelta(days=1):
                streak += 1
                check = d
            else:
                break
    if streak >= 3:  award('streak_3')
    if streak >= 7:  award('streak_7')
    if streak >= 30: award('streak_30')

    # ── logros derivados de los datos existentes ──
    local_sessions = [(_local(s.started_at), s) for s in completed]
    if sum(1 for ls, _ in local_sessions if 4 <= ls.hour < 7) >= 5:
        award('early_bird')
    if sum(1 for ls, _ in local_sessions if ls.hour >= 22 or ls.hour < 4) >= 5:
        award('night_owl')
    if any(s.duration_seconds >= 4 * 3600 for s in completed):
        award('marathon')
    dmap = _day_totals(completed)
    if any(dmap.get(d, 0) >= 7200 and dmap.get(d + timedelta(days=1), 0) >= 7200
           for d in dmap if d.weekday() == 5):
        award('weekend_warrior')
    wk_subj = defaultdict(set)
    for ls, s in local_sessions:
        if s.subject:
            wk_subj[_monday(ls.date())].add(s.subject.strip().lower())
    if any(len(v) >= 5 for v in wk_subj.values()):
        award('multi_subject')
    ds = sorted(dmap)
    if any((b - a).days > 7 for a, b in zip(ds, ds[1:])):
        award('comeback')

    db.session.commit()
    return streak, new_badges

# ── Pages ─────────────────────────────────────────────
@main.route('/')
def index():
    return render_template('index.html')

# ── Users ─────────────────────────────────────────────
@main.route('/users', methods=['POST'])
def create_user():
    data = request.get_json()
    username = data.get('username', '').strip()
    if not username:
        return jsonify({'error': 'Nombre requerido'}), 400
    if User.query.filter_by(username=username).first():
        return jsonify({'error': 'Usuario ya existe'}), 409
    user = User(username=username)
    db.session.add(user)
    db.session.commit()
    return jsonify({'id': user.id, 'username': user.username}), 201

@main.route('/users/<username>/login')
def login(username):
    user = User.query.filter_by(username=username).first()
    if not user:
        return jsonify({'error': 'Usuario no encontrado'}), 404
    return jsonify({'id': user.id, 'username': user.username})

# ── Timer ─────────────────────────────────────────────
@main.route('/timer/start', methods=['POST'])
def start_timer():
    data = request.get_json()
    user_id = data.get('user_id')
    if ActiveTimer.query.get(user_id):
        return jsonify({'error': 'Cronómetro ya corriendo'}), 400
    now = datetime.utcnow()
    db.session.add(ActiveTimer(user_id=user_id, started_at=now, accumulated_seconds=0))
    db.session.add(StudySession(user_id=user_id, started_at=now))
    db.session.commit()
    return jsonify({'started_at': now.isoformat()})

@main.route('/timer/pause', methods=['POST'])
def pause_timer():
    data = request.get_json()
    user_id = data.get('user_id')
    timer = ActiveTimer.query.get(user_id)
    if not timer:
        return jsonify({'error': 'No hay cronómetro activo'}), 400
    if timer.paused_at:
        return jsonify({'error': 'Ya está pausado'}), 400
    now = datetime.utcnow()
    timer.accumulated_seconds += int((now - timer.started_at).total_seconds())
    timer.paused_at = now
    db.session.commit()
    return jsonify({'accumulated_seconds': timer.accumulated_seconds})

@main.route('/timer/resume', methods=['POST'])
def resume_timer():
    data = request.get_json()
    user_id = data.get('user_id')
    timer = ActiveTimer.query.get(user_id)
    if not timer or not timer.paused_at:
        return jsonify({'error': 'No hay cronómetro pausado'}), 400
    now = datetime.utcnow()
    timer.started_at = now
    timer.paused_at = None
    db.session.commit()
    return jsonify({'resumed_at': now.isoformat()})

@main.route('/timer/stop', methods=['POST'])
def stop_timer():
    data = request.get_json()
    user_id = data.get('user_id')
    subject = data.get('subject', '').strip() or None
    timer = ActiveTimer.query.get(user_id)
    if not timer:
        return jsonify({'error': 'No hay cronómetro activo'}), 400
    now = datetime.utcnow()
    if timer.paused_at:
        duration = timer.accumulated_seconds
    else:
        duration = timer.accumulated_seconds + int((now - timer.started_at).total_seconds())
    session = (StudySession.query
               .filter_by(user_id=user_id, ended_at=None)
               .order_by(StudySession.id.desc()).first())
    if session:
        session.ended_at = now
        session.duration_seconds = duration
        session.subject = subject
    db.session.delete(timer)
    db.session.commit()
    user = User.query.get(user_id)
    streak, _ = check_and_award_badges(user)
    return jsonify({'duration_seconds': duration, 'streak': streak})

# ── Goals ─────────────────────────────────────────────
@main.route('/goals', methods=['POST'])
def set_goal():
    data = request.get_json()
    user_id = data.get('user_id')
    goal = Goal.query.filter_by(user_id=user_id).first()
    if not goal:
        goal = Goal(user_id=user_id)
        db.session.add(goal)
    goal.daily_hours  = float(data.get('daily_hours', 2))
    goal.weekly_hours = float(data.get('weekly_hours', 10))
    db.session.commit()
    return jsonify({'ok': True})

# ── Bets ──────────────────────────────────────────────
@main.route('/bets', methods=['GET'])
def get_bets():
    bets = Bet.query.order_by(Bet.created_at.desc()).limit(10).all()
    return jsonify([{
        'id': b.id, 'description': b.description,
        'week_start': str(b.week_start), 'resolved': b.resolved,
        'winner_id': b.winner_id, 'created_by': b.created_by
    } for b in bets])

@main.route('/bets', methods=['POST'])
def create_bet():
    data = request.get_json()
    week_start = date.today() - timedelta(days=date.today().weekday())
    bet = Bet(
        description=data.get('description', ''),
        created_by=data.get('user_id'),
        week_start=week_start
    )
    db.session.add(bet)
    db.session.commit()
    return jsonify({'id': bet.id, 'description': bet.description})

@main.route('/bets/<int:bet_id>/resolve', methods=['POST'])
def resolve_bet(bet_id):
    data = request.get_json()
    bet = Bet.query.get_or_404(bet_id)
    bet.winner_id = data.get('winner_id')
    bet.resolved = True
    db.session.commit()
    return jsonify({'ok': True})

# ── Sessions history ──────────────────────────────────
@main.route('/sessions/<int:user_id>')
def get_sessions(user_id):
    sessions = (StudySession.query
                .filter_by(user_id=user_id)
                .filter(StudySession.ended_at.isnot(None))
                .order_by(StudySession.started_at.desc())
                .limit(50).all())
    return jsonify([{
        'id': s.id,
        'started_at': s.started_at.strftime('%d/%m/%Y %H:%M'),
        'duration_seconds': s.duration_seconds,
        'subject': s.subject or '—'
    } for s in sessions])

# ── Stats ─────────────────────────────────────────────
@main.route('/stats')
def get_stats():
    users = User.query.all()
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    result = []

    for u in users:
        completed = [s for s in u.sessions if s.ended_at]
        total      = sum(s.duration_seconds for s in completed)
        today_secs = sum(s.duration_seconds for s in completed if s.started_at.date() == today)
        week_secs  = sum(s.duration_seconds for s in completed if s.started_at.date() >= week_start)
        sessions_week   = len([s for s in completed if s.started_at.date() >= week_start])
        avg_session_sec = round(total / len(completed)) if completed else 0

        active_elapsed = None
        active_paused  = False
        if u.timer:
            if u.timer.paused_at:
                active_elapsed = u.timer.accumulated_seconds
                active_paused  = True
            else:
                active_elapsed = u.timer.accumulated_seconds + int((datetime.utcnow() - u.timer.started_at).total_seconds())

        # streak
        study_days = sorted({s.started_at.date() for s in completed}, reverse=True)
        streak = 0
        if study_days:
            check = today
            for d in study_days:
                if d == check or d == check - timedelta(days=1):
                    streak += 1; check = d
                else: break

        # mejor racha histórica (distinta de la racha actual)
        ordered_days = sorted(study_days)
        best_streak, run, prev_day = 0, 0, None
        for d in ordered_days:
            run = run + 1 if prev_day and (d - prev_day).days == 1 else 1
            best_streak = max(best_streak, run)
            prev_day = d

        # desglose por materia (top 5)
        subj_map = defaultdict(int)
        for s in completed:
            subj_map[s.subject or 'Sin materia'] += s.duration_seconds
        subjects = [{'subject': k, 'seconds': v}
                    for k, v in sorted(subj_map.items(), key=lambda x: -x[1])][:5]

        # last 7 days
        day_map = defaultdict(int)
        for s in completed:
            day_map[str(s.started_at.date())] += s.duration_seconds
        history = [{'day': d, 'seconds': secs} for d, secs in sorted(day_map.items())][-7:]
        best_day_seconds = max(day_map.values(), default=0)

        # goal
        goal = {'daily_hours': 2.0, 'weekly_hours': 10.0}
        if u.goal:
            goal = {'daily_hours': u.goal.daily_hours, 'weekly_hours': u.goal.weekly_hours}

        # badges
        badges = [{'key': b.badge_key, **BADGES.get(b.badge_key, {})} for b in u.badges]

        result.append({
            'id': u.id, 'username': u.username,
            'total_seconds': total,
            'total_sessions': len(completed),
            'today_seconds': today_secs,
            'week_seconds': week_secs,
            'active_elapsed': active_elapsed,
            'active_paused': active_paused,
            'streak': streak,
            'best_streak': best_streak,
            'best_day_seconds': best_day_seconds,
            'sessions_this_week': sessions_week,
            'avg_session_seconds': avg_session_sec,
            'subjects': subjects,
            'history': history,
            'goal': goal,
            'badges': badges,
        })

    result.sort(key=lambda x: x['total_seconds'], reverse=True)
    return jsonify(result)

# ── Activity (calendar heatmap + time-of-day) ─────────
# Argentina no usa horario de verano desde 2009, así que un offset
# fijo de -3 hs sobre el UTC guardado en started_at es suficiente.
LOCAL_UTC_OFFSET_HOURS = -3

def _bucket_for_hour(hour):
    if 0 <= hour < 6:   return 'madrugada'
    if 6 <= hour < 13:  return 'mañana'
    if 13 <= hour < 20: return 'tarde'
    return 'noche'

@main.route('/activity/<int:user_id>')
def get_activity(user_id):
    user = User.query.get_or_404(user_id)
    since = date.today() - timedelta(days=89)
    completed = [s for s in user.sessions if s.ended_at and s.started_at.date() >= since]

    day_map = defaultdict(int)
    for s in completed:
        day_map[str(s.started_at.date())] += s.duration_seconds

    buckets = {'madrugada': 0, 'mañana': 0, 'tarde': 0, 'noche': 0}
    for s in completed:
        local_hour = (s.started_at.hour + LOCAL_UTC_OFFSET_HOURS) % 24
        buckets[_bucket_for_hour(local_hour)] += s.duration_seconds

    top_bucket = max(buckets, key=buckets.get) if any(buckets.values()) else None

    return jsonify({
        'days': dict(day_map),
        'time_buckets': buckets,
        'top_bucket': top_bucket
    })

# ── Cápsula del tiempo ─────────────────────────────────
MONTHS_ES = ['', 'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
             'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']
WEEKDAYS_ES = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']

def _month_bounds(year, month):
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return start, end

def _build_title(ctx):
    """Devuelve el primer título de titles.py cuya condición se cumple."""
    for label, icon, cond in TITLE_RULES:
        try:
            if cond(ctx):
                return {'label': label, 'icon': icon}
        except Exception:
            continue  # una regla con error no tumba la cápsula
    return {'label': DEFAULT_TITLE[0], 'icon': DEFAULT_TITLE[1]}

def generate_capsule(user_id, year, month):
    user = User.query.get_or_404(user_id)
    start, end = _month_bounds(year, month)
    prev_month = 12 if month == 1 else month - 1
    prev_year  = year - 1 if month == 1 else year
    prev_start, prev_end = _month_bounds(prev_year, prev_month)

    completed  = [s for s in user.sessions if s.ended_at]
    this_month = [s for s in completed if start <= s.started_at.date() < end]
    prev_month_sessions = [s for s in completed if prev_start <= s.started_at.date() < prev_end]

    total_seconds      = sum(s.duration_seconds for s in this_month)
    prev_total_seconds = sum(s.duration_seconds for s in prev_month_sessions)

    if prev_total_seconds > 0:
        change_pct = round((total_seconds - prev_total_seconds) / prev_total_seconds * 100)
    else:
        change_pct = None  # no hay mes anterior con datos para comparar

    total_sessions = len(this_month)
    avg_session_seconds = round(total_seconds / total_sessions) if total_sessions else 0

    # racha más larga dentro del mes (días consecutivos con al menos una sesión)
    study_days = sorted({s.started_at.date() for s in this_month})
    best_streak, run, prev_day = 0, 0, None
    for d in study_days:
        run = run + 1 if prev_day and (d - prev_day).days == 1 else 1
        best_streak = max(best_streak, run)
        prev_day = d

    # día de la semana más productivo
    weekday_secs = defaultdict(int)
    for s in this_month:
        weekday_secs[s.started_at.weekday()] += s.duration_seconds
    top_weekday = max(weekday_secs, key=weekday_secs.get) if weekday_secs else None

    # franja horaria dominante (misma lógica que /activity)
    buckets = {'madrugada': 0, 'mañana': 0, 'tarde': 0, 'noche': 0}
    for s in this_month:
        local_hour = (s.started_at.hour + LOCAL_UTC_OFFSET_HOURS) % 24
        buckets[_bucket_for_hour(local_hour)] += s.duration_seconds
    top_bucket = max(buckets, key=buckets.get) if any(buckets.values()) else None

    # materia top y desglose
    subj_map = defaultdict(int)
    for s in this_month:
        subj_map[s.subject or 'Sin materia'] += s.duration_seconds
    top_subject = max(subj_map, key=subj_map.get) if subj_map else None

    # sesión más larga del mes
    longest = max(this_month, key=lambda s: s.duration_seconds, default=None)

    # logros ganados en el mes
    month_badges = [
        {'key': b.badge_key, **BADGES.get(b.badge_key, {})}
        for b in UserBadge.query.filter_by(user_id=user_id)
                 .filter(UserBadge.earned_at >= start, UserBadge.earned_at < end).all()
    ]

    # cabeza a cabeza con el rival (asume duelo de 2 jugadores, como el resto de la app)
    rival = User.query.filter(User.id != user_id).first()
    rival_seconds = 0
    if rival:
        rival_seconds = sum(
            s.duration_seconds for s in rival.sessions
            if s.ended_at and start <= s.started_at.date() < end
        )

    n_total = total_seconds or 1
    lh = lambda x: (x.started_at.hour + LOCAL_UTC_OFFSET_HOURS) % 24
    ctx = {
        'is_current_month': (year == date.today().year and month == date.today().month),
        'total_hours': total_seconds / 3600,
        'prev_hours': prev_total_seconds / 3600,
        'change_pct': change_pct,
        'sessions': total_sessions,
        'avg_session_min': avg_session_seconds / 60,
        'longest_hours': (longest.duration_seconds / 3600) if longest else 0,
        'best_streak': best_streak,
        'days_studied': len(study_days),
        'days_in_month': calendar.monthrange(year, month)[1],
        'top_bucket': top_bucket,
        'bucket_share': {k: v / n_total for k, v in buckets.items()},
        'top_weekday': top_weekday,
        'weekend_share': (weekday_secs.get(5, 0) + weekday_secs.get(6, 0)) / n_total,
        'subjects_count': len([k for k in subj_map if k != 'Sin materia']),
        'top_subject_share': (max(subj_map.values()) / n_total) if subj_map else 0,
        'badges_count': len(month_badges),
        'early_sessions': sum(1 for x in this_month if 4 <= lh(x) < 7),
        'night_sessions': sum(1 for x in this_month if lh(x) >= 22 or lh(x) < 4),
        'rival_hours': (rival_seconds / 3600) if rival else None,
        'diff_vs_rival_hours': ((total_seconds - rival_seconds) / 3600) if rival else None,
        'won_month': (total_seconds > rival_seconds) if rival else None,
    }
    title = _build_title(ctx)

    return {
        'user_id': user_id,
        'username': user.username,
        'year': year,
        'month': month,
        'month_name': MONTHS_ES[month],
        'is_current_month': (year == date.today().year and month == date.today().month),
        'total_seconds': total_seconds,
        'prev_total_seconds': prev_total_seconds,
        'change_pct': change_pct,
        'total_sessions': total_sessions,
        'avg_session_seconds': avg_session_seconds,
        'best_streak': best_streak,
        'top_weekday_label': WEEKDAYS_ES[top_weekday] if top_weekday is not None else None,
        'top_bucket': top_bucket,
        'time_buckets': buckets,
        'top_subject': top_subject,
        'subjects': [{'subject': k, 'seconds': v}
                     for k, v in sorted(subj_map.items(), key=lambda x: -x[1])][:5],
        'longest_session': {
            'seconds': longest.duration_seconds,
            'date': longest.started_at.strftime('%d/%m/%Y'),
            'subject': longest.subject or '—',
        } if longest else None,
        'badges_earned': month_badges,
        'rival_username': rival.username if rival else None,
        'rival_seconds': rival_seconds,
        'won_month': (total_seconds > rival_seconds) if rival else None,
        'title': title,
    }

@main.route('/capsule/<int:user_id>/<int:year>/<int:month>')
def get_capsule(user_id, year, month):
    today = date.today()
    is_current = (year == today.year and month == today.month)

    # el mes en curso nunca se cachea: sigue cambiando hasta que cierre
    if not is_current:
        existing = TimeCapsule.query.filter_by(user_id=user_id, year=year, month=month).first()
        if existing:
            return jsonify(existing.data_json)

    data = generate_capsule(user_id, year, month)

    if not is_current:
        db.session.add(TimeCapsule(user_id=user_id, year=year, month=month, data_json=data))
        db.session.commit()

    return jsonify(data)

@main.route('/capsule/<int:user_id>/available')
def get_available_capsules(user_id):
    user = User.query.get_or_404(user_id)
    completed = [s for s in user.sessions if s.ended_at]
    months = sorted({(s.started_at.year, s.started_at.month) for s in completed}, reverse=True)
    return jsonify([{'year': y, 'month': m, 'month_name': MONTHS_ES[m]} for y, m in months])

# ── Insights (todo calculado con las sesiones existentes) ──
def _local(dt):
    return dt + timedelta(hours=LOCAL_UTC_OFFSET_HOURS)

def _monday(d):
    return d - timedelta(days=d.weekday())

def _day_totals(completed):
    m = defaultdict(int)
    for s in completed:
        m[_local(s.started_at).date()] += s.duration_seconds
    return m

def _merge_intervals(iv):
    out = []
    for st, en in sorted(iv):
        if out and st <= out[-1][1]:
            if en > out[-1][1]:
                out[-1] = (out[-1][0], en)
        else:
            out.append((st, en))
    return out

def _overlap_seconds(a, b):
    i = j = 0
    total = 0.0
    while i < len(a) and j < len(b):
        st = max(a[i][0], b[j][0])
        en = min(a[i][1], b[j][1])
        if en > st:
            total += (en - st).total_seconds()
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return int(total)

def _user_insights(user):
    completed = [s for s in user.sessions if s.ended_at]
    if not completed:
        return None
    now = datetime.utcnow()
    today = _local(now).date()
    day_map = _day_totals(completed)
    week_map = defaultdict(int)
    for d, secs in day_map.items():
        week_map[_monday(d)] += secs

    # foco: tiempo efectivo vs. tiempo que la sesión estuvo abierta
    def focus_of(sessions):
        wall = sum(max(0, (s.ended_at - s.started_at).total_seconds()) for s in sessions)
        act = sum(s.duration_seconds for s in sessions)
        return round(min(100, act / wall * 100)) if wall > 0 else None
    recent = [s for s in completed if s.started_at >= now - timedelta(days=30)]
    focus = {'overall': focus_of(completed), 'last_30d': focus_of(recent)}

    # récords personales
    best_day = max(day_map, key=day_map.get)
    best_week = max(week_map, key=week_map.get)
    longest = max(completed, key=lambda s: s.duration_seconds)
    records = {
        'best_day': {'date': best_day.strftime('%d/%m/%Y'), 'seconds': day_map[best_day]},
        'best_week': {'date': best_week.strftime('%d/%m/%Y'), 'seconds': week_map[best_week]},
        'longest_session': {'date': _local(longest.started_at).strftime('%d/%m/%Y'),
                            'seconds': longest.duration_seconds,
                            'subject': longest.subject or '—'},
    }

    # semana tipo: matriz día de la semana x franja horaria
    bucket_keys = ['madrugada', 'mañana', 'tarde', 'noche']
    matrix = [[0] * 4 for _ in range(7)]
    for s in completed:
        ls = _local(s.started_at)
        matrix[ls.weekday()][bucket_keys.index(_bucket_for_hour(ls.hour))] += s.duration_seconds
    flat_max = max(max(r) for r in matrix)
    top_cell = None
    if flat_max > 0:
        for i, r in enumerate(matrix):
            for j, v in enumerate(r):
                if v == flat_max:
                    top_cell = {'weekday': WEEKDAYS_ES[i], 'bucket': bucket_keys[j]}

    # efecto "arrancar temprano"
    first_start = {}
    for s in completed:
        ls = _local(s.started_at)
        h = ls.hour + ls.minute / 60
        d = ls.date()
        if d not in first_start or h < first_start[d]:
            first_start[d] = h
    early = [day_map[d] for d, h in first_start.items() if 4 <= h < 10]
    other = [day_map[d] for d, h in first_start.items() if not (4 <= h < 10)]
    early_effect = None
    if len(early) >= 3 and len(other) >= 3:
        ea, oa = sum(early) / len(early), sum(other) / len(other)
        early_effect = {'early_days': len(early), 'other_days': len(other),
                        'early_avg': round(ea), 'other_avg': round(oa),
                        'diff_pct': round((ea - oa) / oa * 100) if oa > 0 else None}

    # duración de sesión: cortas / medias / largas
    groups = {'corta': [0, 0], 'media': [0, 0], 'larga': [0, 0]}
    for s in completed:
        k = 'corta' if s.duration_seconds < 1800 else ('media' if s.duration_seconds < 7200 else 'larga')
        groups[k][0] += 1
        groups[k][1] += s.duration_seconds
    lengths = {k: {'count': v[0], 'seconds': v[1]} for k, v in groups.items()}

    # dónde se cortan las rachas
    days_sorted = sorted(day_map)
    breaks = [0] * 7
    for a, b in zip(days_sorted, days_sorted[1:]):
        if (b - a).days > 1:
            breaks[(a + timedelta(days=1)).weekday()] += 1
    total_breaks = sum(breaks)
    streak_breaks = {
        'total': total_breaks,
        'top_weekday': WEEKDAYS_ES[breaks.index(max(breaks))] if total_breaks >= 2 else None,
    }

    # cumplimiento de metas (usa la meta actual)
    goal = user.goal
    dh = goal.daily_hours if goal else 2.0
    wh = goal.weekly_hours if goal else 10.0
    d_thr = max(dh, 0.01) * 3600
    w_thr = max(wh, 0.01) * 3600
    met_days = sum(1 for v in day_map.values() if v >= d_thr)
    met_weeks = sum(1 for v in week_map.values() if v >= w_thr)
    span = (today - days_sorted[0]).days + 1
    check = today if day_map.get(today, 0) >= d_thr else today - timedelta(days=1)
    goal_streak = 0
    while day_map.get(check, 0) >= d_thr:
        goal_streak += 1
        check -= timedelta(days=1)
    goals = {'daily_hours': dh, 'weekly_hours': wh, 'days_met': met_days,
             'weeks_met': met_weeks, 'pct_of_days': round(met_days / span * 100) if span > 0 else 0,
             'current_streak': goal_streak}

    # materias: última vez y peso sobre el total (solo sesiones con materia)
    subj = {}
    for s in completed:
        if not s.subject:
            continue
        d = _local(s.started_at).date()
        e = subj.setdefault(s.subject, {'seconds': 0, 'last': d})
        e['seconds'] += s.duration_seconds
        if d > e['last']:
            e['last'] = d
    named_total = sum(v['seconds'] for v in subj.values()) or 1
    subjects = sorted(
        [{'subject': k, 'seconds': v['seconds'],
          'share': round(v['seconds'] / named_total * 100),
          'days_since': (today - v['last']).days} for k, v in subj.items()],
        key=lambda x: -x['days_since'])[:8]

    return {'total_seconds': sum(x.duration_seconds for x in completed),
            'focus': focus, 'records': records, 'week_matrix': matrix,
            'top_cell': top_cell, 'early_effect': early_effect, 'lengths': lengths,
            'streak_breaks': streak_breaks, 'goals': goals, 'subjects': subjects}

def _scoreboard(me, rival):
    mine = _day_totals([s for s in me.sessions if s.ended_at])
    theirs = _day_totals([s for s in rival.sessions if s.ended_at])
    days = sorted(set(mine) | set(theirs))

    def tally(keyfn):
        a, b = defaultdict(int), defaultdict(int)
        for d in days:
            a[keyfn(d)] += mine.get(d, 0)
            b[keyfn(d)] += theirs.get(d, 0)
        return (sum(1 for k in a if a[k] > b[k]), sum(1 for k in a if b[k] > a[k]))

    dw = tally(lambda d: d)
    ww = tally(_monday)
    mw = tally(lambda d: (d.year, d.month))

    holder, run = None, 0
    for d in reversed(days):
        x, y = mine.get(d, 0), theirs.get(d, 0)
        if x == y:
            continue
        leader = me.id if x > y else rival.id
        if holder is None:
            holder, run = leader, 1
        elif leader == holder:
            run += 1
        else:
            break
    streak = None
    if holder is not None:
        streak = {'holder_id': holder,
                  'holder_name': me.username if holder == me.id else rival.username,
                  'days': run}

    return {
        'me':    {'days': dw[0], 'weeks': ww[0], 'months': mw[0],
                  'bets': Bet.query.filter_by(winner_id=me.id, resolved=True).count()},
        'rival': {'days': dw[1], 'weeks': ww[1], 'months': mw[1],
                  'bets': Bet.query.filter_by(winner_id=rival.id, resolved=True).count()},
        'streak': streak,
    }

def _together(me, rival):
    a = _merge_intervals([(s.started_at, s.ended_at) for s in me.sessions if s.ended_at])
    b = _merge_intervals([(s.started_at, s.ended_at) for s in rival.sessions if s.ended_at])
    cut = datetime.utcnow() - timedelta(days=30)
    a30 = [(max(x, cut), y) for x, y in a if y > cut]
    b30 = [(max(x, cut), y) for x, y in b if y > cut]
    return {'total_seconds': _overlap_seconds(a, b),
            'last_30d_seconds': _overlap_seconds(a30, b30)}

DEFAULT_HOURS_PER_SUBJECT = 80

def _grad_inputs(user):
    """Datos para proyectar la fecha de egreso. La cuenta final se hace en el frontend,
    así la persona puede ajustar las horas por materia y ver el resultado al instante."""
    completed = [x for x in user.sessions if x.ended_at]
    plan = _plan_for(user.id, completed)
    subs = plan['subjects']
    if not subs:
        return {'has_plan': False}
    approved = [x for x in subs if x['status'] == 'approved']
    now = datetime.utcnow()
    weekly = best = 0.0
    if completed:
        first = min(x.started_at for x in completed)
        span_days = max(7, min(56, (now - first).days + 1))
        recent = sum(x.duration_seconds for x in completed if x.started_at >= now - timedelta(days=56))
        weekly = recent / 3600 / (span_days / 7)
        week_map = defaultdict(int)
        for d, secs in _day_totals(completed).items():
            week_map[_monday(d)] += secs
        top = sorted(week_map.values(), reverse=True)[:3]
        best = sum(top) / len(top) / 3600
    with_hours = [x['seconds'] for x in approved if x['seconds'] >= 3600]
    if len(with_hours) >= 2:
        hps, basis = round(sum(with_hours) / len(with_hours) / 3600), 'real'
    else:
        hps, basis = DEFAULT_HOURS_PER_SUBJECT, 'default'
    return {'has_plan': True, 'total': len(subs), 'approved': len(approved),
            'remaining': len(subs) - len(approved),
            'weekly_hours': round(weekly, 1), 'best_weeks_hours': round(best, 1),
            'hps': max(hps, 1), 'hps_basis': basis}

@main.route('/insights/<int:user_id>')
def get_insights(user_id):
    user = User.query.get_or_404(user_id)
    rival = User.query.filter(User.id != user_id).first()
    payload = {'me': _user_insights(user), 'rival': None,
               'grad': {'me': _grad_inputs(user), 'rival': _grad_inputs(rival) if rival else None}}
    if rival:
        payload['rival'] = {'id': rival.id, 'username': rival.username}
        payload['scoreboard'] = _scoreboard(user, rival)
        payload['together'] = _together(user, rival)
    return jsonify(payload)

# ── Perfil y plan de estudios (materias y correlativas) ──
STATUSES = ('pending', 'studying', 'regular', 'approved')
TERMS = {'1C': '1C', '2C': '2C', 'ANUAL': 'Anual', 'A': 'Anual'}

def _norm(t):
    # sin tildes ni mayúsculas, para que "Física" y "FISICA" sean la misma materia
    t = unicodedata.normalize('NFD', ' '.join((t or '').split()).lower())
    return ''.join(c for c in t if unicodedata.category(c) != 'Mn')

def _clean_term(t):
    return TERMS.get((t or '').strip().upper())

def _int_or_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None

def _parse_prereqs(text):
    """'Análisis 1, Álgebra (A)' -> [('Análisis 1','regular'), ('Álgebra','approved')]"""
    out = []
    for part in (text or '').replace(';', ',').split(','):
        part = part.strip()
        needs = 'regular'
        m = re.search(r'\((a|r)\)\s*$', part, re.I)
        if m:
            needs = 'approved' if m.group(1).lower() == 'a' else 'regular'
            part = part[:m.start()].strip()
        if part:
            out.append((part, needs))
    return out

def _would_cycle(subject_id, requires_id):
    if subject_id == requires_id:
        return True
    seen, stack = set(), [requires_id]
    while stack:
        cur = stack.pop()
        if cur == subject_id:
            return True
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(l.requires_id for l in SubjectPrereq.query.filter_by(subject_id=cur).all())
    return False

def _set_prereqs(subj, parsed):
    warnings = []
    SubjectPrereq.query.filter_by(subject_id=subj.id).delete()
    existing = {_norm(x.name): x for x in Subject.query.filter_by(user_id=subj.user_id).all()}
    for name, needs in parsed:
        req = existing.get(_norm(name))
        if not req:
            warnings.append(f'No encontré la materia "{name}" (para "{subj.name}")')
            continue
        if _would_cycle(subj.id, req.id):
            warnings.append(f'"{name}" crearía un ciclo de correlativas en "{subj.name}"')
            continue
        if SubjectPrereq.query.filter_by(subject_id=subj.id, requires_id=req.id).first():
            continue
        db.session.add(SubjectPrereq(subject_id=subj.id, requires_id=req.id, needs=needs))
        db.session.flush()
    return warnings

def _apply_fields(subj, data):
    """Aplica los campos presentes en data. Devuelve un mensaje de error o None."""
    if 'name' in data:
        name = ' '.join((data.get('name') or '').split())[:120]
        if not name:
            return 'Nombre requerido'
        for x in Subject.query.filter_by(user_id=subj.user_id).all():
            if x.id != subj.id and _norm(x.name) == _norm(name):
                return 'Ya existe una materia con ese nombre'
        subj.name = name
    if 'year' in data:
        y = _int_or_none(data.get('year'))
        subj.year = y if y and 1 <= y <= 9 else None
    if 'term' in data:
        subj.term = _clean_term(data.get('term'))
    if 'status' in data:
        if data['status'] not in STATUSES:
            return 'Estado inválido'
        subj.status = data['status']
    if 'grade' in data or 'status' in data:
        g = data.get('grade', subj.grade)
        try:
            g = float(g) if g not in (None, '') else None
        except (TypeError, ValueError):
            return 'Nota inválida'
        if g is not None and not (0 <= g <= 10):
            return 'La nota debe estar entre 0 y 10'
        subj.grade = g if subj.status == 'approved' else None
    return None

def _plan_for(user_id, completed):
    subs = Subject.query.filter_by(user_id=user_id).all()
    by_id = {x.id: x for x in subs}
    links = SubjectPrereq.query.filter(SubjectPrereq.subject_id.in_(list(by_id))).all() if by_id else []
    prereqs, unlocks = defaultdict(list), defaultdict(int)
    for l in links:
        if l.requires_id in by_id:
            prereqs[l.subject_id].append((l.requires_id, l.needs))
            unlocks[l.requires_id] += 1
    secs = defaultdict(int)
    for sess in completed:
        if sess.subject:
            secs[_norm(sess.subject)] += sess.duration_seconds

    def met(req_status, needs):
        return req_status == 'approved' or (needs == 'regular' and req_status == 'regular')

    items = []
    for x in subs:
        plist, missing, not_approved = [], [], []
        for rid, needs in prereqs[x.id]:
            r = by_id[rid]
            ok = met(r.status, needs)
            plist.append({'id': rid, 'name': r.name, 'needs': needs, 'met': ok})
            if not ok:
                missing.append({'name': r.name, 'needs': needs})
            if r.status != 'approved':
                not_approved.append(r.name)
        can_cursar = not missing
        can_rendir = x.status == 'regular' and not not_approved
        display = x.status if x.status != 'pending' else ('available' if can_cursar else 'locked')
        items.append({
            'id': x.id, 'name': x.name, 'year': x.year, 'term': x.term,
            'status': x.status, 'display': display, 'grade': x.grade,
            'prereqs': plist, 'missing': missing,
            'final_missing': not_approved if x.status == 'regular' else [],
            'can_cursar': can_cursar, 'can_rendir': can_rendir,
            'unlocks': unlocks[x.id], 'seconds': secs[_norm(x.name)],
        })
    items.sort(key=lambda i: (i['year'] is None, i['year'] or 0, i['term'] or 'Z', i['name'].lower()))

    counts = defaultdict(int)
    for i in items:
        counts[i['display']] += 1
    grades = [i['grade'] for i in items if i['status'] == 'approved' and i['grade'] is not None]
    total = len(items)
    priorities = sorted([i for i in items if i['display'] in ('available', 'studying') and i['unlocks'] > 0],
                        key=lambda i: -i['unlocks'])[:3]
    return {
        'subjects': items,
        'summary': {
            'total': total,
            'approved': counts['approved'], 'regular': counts['regular'],
            'studying': counts['studying'], 'available': counts['available'],
            'locked': counts['locked'],
            'pct_approved': round(counts['approved'] / total * 100) if total else 0,
            'avg_grade': round(sum(grades) / len(grades), 2) if grades else None,
            'plan_seconds': sum(i['seconds'] for i in items),
        },
        'priorities': [{'name': i['name'], 'unlocks': i['unlocks']} for i in priorities],
        'ready_finals': [i['name'] for i in items if i['can_rendir']],
    }

@main.route('/profile/<int:user_id>')
def get_profile(user_id):
    user = User.query.get_or_404(user_id)
    completed = [x for x in user.sessions if x.ended_at]
    payload = {
        'id': user.id, 'username': user.username,
        'member_since': user.created_at.strftime('%d/%m/%Y') if user.created_at else None,
        'total_seconds': sum(x.duration_seconds for x in completed),
        'total_sessions': len(completed),
        'badges': len(user.badges),
    }
    payload.update(_plan_for(user_id, completed))
    return jsonify(payload)

@main.route('/subjects/<int:user_id>')
def list_subjects(user_id):
    subs = Subject.query.filter_by(user_id=user_id).order_by(Subject.name).all()
    return jsonify([{'id': x.id, 'name': x.name} for x in subs])

@main.route('/subjects', methods=['POST'])
def create_subject():
    data = request.get_json() or {}
    user_id = data.get('user_id')
    User.query.get_or_404(user_id)
    subj = Subject(user_id=user_id, name='', status='pending')
    err = _apply_fields(subj, data)
    if err:
        return jsonify({'error': err}), 400 if err != 'Ya existe una materia con ese nombre' else 409
    db.session.add(subj)
    db.session.flush()
    warnings = _set_prereqs(subj, _parse_prereqs(data.get('prereqs_text'))) if data.get('prereqs_text') else []
    db.session.commit()
    return jsonify({'id': subj.id, 'warnings': warnings}), 201

@main.route('/subjects/<int:subject_id>', methods=['PUT'])
def update_subject(subject_id):
    subj = Subject.query.get_or_404(subject_id)
    data = request.get_json() or {}
    err = _apply_fields(subj, data)
    if err:
        db.session.rollback()
        return jsonify({'error': err}), 400
    warnings = []
    if 'prereqs_text' in data:
        warnings = _set_prereqs(subj, _parse_prereqs(data.get('prereqs_text')))
    db.session.commit()
    return jsonify({'ok': True, 'warnings': warnings})

@main.route('/subjects/<int:subject_id>', methods=['DELETE'])
def delete_subject(subject_id):
    subj = Subject.query.get_or_404(subject_id)
    SubjectPrereq.query.filter(db.or_(SubjectPrereq.subject_id == subject_id,
                                      SubjectPrereq.requires_id == subject_id)).delete(synchronize_session=False)
    db.session.delete(subj)
    db.session.commit()
    return jsonify({'ok': True})

@main.route('/subjects/import', methods=['POST'])
def import_subjects():
    """Una materia por línea: Nombre | año | cuatrimestre | correlativas (separadas por coma, (A) = aprobada)"""
    data = request.get_json() or {}
    user_id = data.get('user_id')
    User.query.get_or_404(user_id)
    lines = [l.strip() for l in (data.get('text') or '').splitlines()
             if l.strip() and not l.strip().startswith('#')][:200]
    existing = {_norm(x.name): x for x in Subject.query.filter_by(user_id=user_id).all()}
    created = updated = 0
    rows = []
    for line in lines:
        parts = [p.strip() for p in line.split('|')]
        name = ' '.join(parts[0].split())[:120]
        if not name:
            continue
        year = _int_or_none(parts[1]) if len(parts) > 1 else None
        year = year if year and 1 <= year <= 9 else None
        term = _clean_term(parts[2]) if len(parts) > 2 else None
        subj = existing.get(_norm(name))
        if subj:
            subj.year, subj.term = year, term
            updated += 1
        else:
            subj = Subject(user_id=user_id, name=name, year=year, term=term, status='pending')
            db.session.add(subj)
            existing[_norm(name)] = subj
            created += 1
        rows.append((subj, parts[3] if len(parts) > 3 else None))
    db.session.flush()
    warnings = []
    for subj, ptxt in rows:
        if ptxt is not None:
            warnings += _set_prereqs(subj, _parse_prereqs(ptxt))
    db.session.commit()
    return jsonify({'created': created, 'updated': updated, 'warnings': warnings})

@main.route('/health')
def health():
    return jsonify({'ok': True})