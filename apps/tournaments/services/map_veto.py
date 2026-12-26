"""Map veto of a match room: who acts when, and what is played once it ends.

``veto`` is the block saved in the room's workflow: sequence, step, pool, bans, picks, selected_map."""


def default_sequence(best_of: int, maps: int) -> list:
    """Two bans, a pick for every game but the last, then bans until one map, the decider, is left. Side 1 starts."""
    picks = max(0, min(best_of, maps) - 1)
    bans = max(0, maps - picks - 1)
    actions = ['ban'] * min(2, bans) + ['pick'] * picks + ['ban'] * max(0, bans - 2)
    return [{'side': 1 + index % 2, 'action': action} for index, action in enumerate(actions)]


def fits(sequence: list, best_of: int, maps: int) -> bool:
    """A saved template suits this match when it picks every map, or every map but one and leaves exactly that one."""
    picks = sum(step['action'] == 'pick' for step in sequence)
    return len(sequence) <= maps and (picks == best_of or (picks == best_of - 1 and len(sequence) == maps - 1))


def starting_with(sequence: list, side: int) -> list:
    """The same steps with ``side`` acting first: the winner of the coin toss."""
    if not sequence or int(sequence[0]['side']) == side:
        return sequence
    return [{**step, 'side': 3 - int(step['side'])} for step in sequence]


def settle(workflow: dict, best_of: int) -> bool:
    """After the last step: the map left over is the decider and the room code comes next. False while steps are left."""
    veto = workflow['veto']
    if int(veto.get('step') or 0) < len(veto.get('sequence') or []):
        return False
    picks = list(veto.get('picks') or [])
    left = [name for name in veto.get('pool') or [] if name not in picks and name not in (veto.get('bans') or [])]
    if left and len(picks) < best_of:
        picks.append(left[0])
    veto.update(picks=picks, selected_map=picks[0] if picks else '', step_expires_at=None)
    credentials = dict(workflow.get('credentials') or {})
    credentials['map'] = credentials.get('map') or veto['selected_map']
    order = workflow.get('phase_order') or []
    workflow.update(credentials=credentials, phase='lobby_setup' if 'lobby_setup' in order else 'live')
    return True
