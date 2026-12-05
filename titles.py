
TITLE_RULES = [
    # ── Duelo ──
    ('El Rey del Duelo',      '👑', lambda c: c['won_month'] and c['diff_vs_rival_hours'] >= 20),
    ('El Subcampeón',         '🥈', lambda c: c['diff_vs_rival_hours'] is not None and -3 <= c['diff_vs_rival_hours'] < 0),

    # ── Esfuerzo extremo ──
    ('El Maratonista',        '🏃', lambda c: c['longest_hours'] >= 6),
    ('El Imparable',          '🔥', lambda c: c['best_streak'] >= 20),
    ('Sin Descanso',          '🗓️', lambda c: not c['is_current_month'] and c['days_studied'] >= 0.9 * c['days_in_month']),
    ('El Constante',          '📆', lambda c: c['best_streak'] >= 10),
    ('Mil Neuronas',          '🧠', lambda c: c['total_hours'] >= 100),

    # ── Horarios ──
    ('El Madrugador',         '🐓', lambda c: c['early_sessions'] >= 5),
    ('El Búho',               '🦉', lambda c: c['night_sessions'] >= 8),
    ('El Nocturno',           '🌙', lambda c: c['top_bucket'] in ('noche', 'madrugada')),
    ('Mañanero de Fierro',    '🌅', lambda c: c['top_bucket'] == 'mañana' and c['bucket_share']['mañana'] >= 0.6),
    ('Tarde de Campeón',      '☀️', lambda c: c['top_bucket'] == 'tarde' and c['bucket_share']['tarde'] >= 0.6),

    # ── Días de la semana ──
    ('El Guerrero del Finde', '⚔️', lambda c: c['weekend_share'] >= 0.45 and c['sessions'] >= 6),
    ('El Lunero',             '😤', lambda c: c['top_weekday'] == 0 and c['sessions'] >= 6),
    ('Viernes de Gloria',     '🎉', lambda c: c['top_weekday'] == 4 and c['sessions'] >= 6),

    # ── Materias ──
    ('El Políglota',          '🌍', lambda c: c['subjects_count'] >= 5),
    ('El Especialista',       '🎯', lambda c: c['subjects_count'] == 1 and c['top_subject_share'] >= 0.9 and c['sessions'] >= 8),

    # ── Evolución ──
    ('El Que Despertó',       '🚀', lambda c: c['change_pct'] is not None and c['change_pct'] >= 50),
    ('La Remontada',          '📈', lambda c: c['change_pct'] is not None and c['change_pct'] >= 20),

    # ── Estilo de sesión ──
    ('Pura Calidad',          '💎', lambda c: c['avg_session_min'] >= 120),
    ('El Velocista',          '⚡', lambda c: c['sessions'] >= 15 and c['avg_session_min'] <= 40),
    ('El Incansable',         '💪', lambda c: c['sessions'] >= 20),

    # ── Logros y volumen ──
    ('Cazador de Logros',     '🏅', lambda c: c['badges_count'] >= 3),
    ('El Cumplidor',          '✅', lambda c: c['total_hours'] >= 40),

    # ── Meses tranquilos ──
    ('El Fantasma',           '👻', lambda c: c['sessions'] <= 2),
    ('El Tranquilo',          '🐢', lambda c: c['total_hours'] < 10),
]

# Si no se cumple ninguna regla de arriba:
DEFAULT_TITLE = ('El Estudiante', '📚')


# ── Prueba rápida: python titles.py ──────────────────────────────────────────
if __name__ == '__main__':
    SAMPLES = {
        'mes normal con rival': {
            'is_current_month': False, 'total_hours': 55, 'prev_hours': 48, 'change_pct': 15, 'sessions': 18,
            'avg_session_min': 50, 'longest_hours': 2.5, 'best_streak': 6, 'days_studied': 17, 'days_in_month': 30,
            'top_bucket': 'tarde', 'bucket_share': {'madrugada': .02, 'mañana': .18, 'tarde': .55, 'noche': .25},
            'top_weekday': 2, 'weekend_share': .2, 'subjects_count': 3, 'top_subject_share': .5, 'badges_count': 1,
            'early_sessions': 0, 'night_sessions': 1, 'rival_hours': 50, 'diff_vs_rival_hours': 5, 'won_month': True},
        'primer mes, sin rival': {
            'is_current_month': True, 'total_hours': 3, 'prev_hours': 0, 'change_pct': None, 'sessions': 2,
            'avg_session_min': 90, 'longest_hours': 2, 'best_streak': 1, 'days_studied': 2, 'days_in_month': 31,
            'top_bucket': 'noche', 'bucket_share': {'madrugada': 0, 'mañana': 0, 'tarde': 0, 'noche': 1},
            'top_weekday': 5, 'weekend_share': 1, 'subjects_count': 0, 'top_subject_share': 0, 'badges_count': 0,
            'early_sessions': 0, 'night_sessions': 2, 'rival_hours': None, 'diff_vs_rival_hours': None, 'won_month': None},
    }
    bad = 0
    for label, icon, cond in TITLE_RULES:
        for name, ctx in SAMPLES.items():
            try:
                cond(ctx)
            except Exception as e:
                bad += 1
                print(f'⚠️  "{label}" falla en "{name}": {type(e).__name__}: {e}')
    print(f'{len(TITLE_RULES)} títulos revisados.', 'Todo bien ✅' if not bad else f'{bad} problema(s) ⚠️')
    def _gana(ctx):
        for label, icon, cond in TITLE_RULES:
            try:
                if cond(ctx):
                    return f'{icon} {label}'
            except Exception:
                pass
        return f'{DEFAULT_TITLE[1]} {DEFAULT_TITLE[0]}'
    for name, ctx in SAMPLES.items():
        print(f'  {name}: {_gana(ctx)}')
