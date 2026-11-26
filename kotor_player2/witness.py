"""The witness: turns what the game reports, once a second, into entries in the record.

Code decides what happened; nothing here asks a model. Each entry is something the companion
was present for: arriving somewhere, a fight and how it ended, a line of conversation it heard,
someone falling, someone gaining a level, someone joining or leaving.
"""
from collections import Counter

from .persona import looks
from .playtest_guard import is_stunt_or_untitled, should_skip_witness_line
from .record import planet_of

CALM_SECONDS = 3  # this long without fighting and the fight is over


def _named(counter, most=6):
    """'two Sith Troopers and a Sith Officer' from a count of names."""
    numbers = {1: 'a', 2: 'two', 3: 'three', 4: 'four', 5: 'five', 6: 'six'}
    parts = []
    for name, count in counter.most_common(most):
        parts.append((numbers.get(count, str(count)) + ' ' + name + ('s' if count > 1 and not name.endswith('s') else '')))
    if not parts:
        return ''
    return parts[0] if len(parts) == 1 else ', '.join(parts[:-1]) + ' and ' + parts[-1]


class Witness:
    def __init__(self, record, own_name):
        self.record = record
        self.own_name = own_name
        self.reset()

    def reset(self):
        self.module = None
        self.party = None
        self.line = None
        self.fight = None
        self.calm = 0
        self.levels = {}
        self.down = set()
        self.known = {}        # hostile creatures seen alive: id -> name (the game renames the dead "Remains")
        self.names = {}        # the party as last seen on their feet: id -> name, for the same reason
        self.heard = None      # how many lines of the game's dialog log have been taken in
        self.muted = False     # set while the player talks with the companion itself: those lines are kept elsewhere
        self.said = set()      # (speaker, words) heard in this place: the same line again is not news
        self.last_other = None # the last one other than the player to speak in a conversation here: whom the player answers
        self.minigame_seen = None

    def see(self, host, place=None, own_id=None):
        """host: the host's state dump. place: played seconds and area names, when the engine reports them.
        Returns the ids of the entries written."""
        if not isinstance(host, dict) or not host.get('module'):
            return []
        place = place if isinstance(place, dict) else {}
        played = place.get('playedSeconds')
        if isinstance(played, int) and self.record.note_played(played):
            # An earlier save was loaded: what the witness was tracking belongs to the other timeline.
            self.reset()
        written = []
        module = host['module']
        area = place.get('areaName') or host.get('area') or ''
        planet = planet_of(module)
        party = [p for p in host.get('party', []) if isinstance(p, dict)]
        nearby = [o for o in host.get('nearby', []) if isinstance(o, dict)]
        by_id = {o.get('id'): o for o in party + nearby}
        own = by_id.get(own_id) if own_id else None
        names = [p.get('name') for p in party if p.get('name')]

        def write(kind, text, how, people=(), source=None):
            written.append(self.record.append(kind, text, how=how, module=module, area=area,
                                              people=people, source=source))

        # Swoop races and Ebon Hawk fighter skirmishes completed while they travel together (F9).
        mg = place.get('minigame') if isinstance(place.get('minigame'), dict) else None
        mg_count = mg.get('count') if mg and type(mg.get('count')) is int else 0
        if self.minigame_seen is None:
            # First tick after opening Witness: only pre-existing counts from before any arrival here are baseline.
            already_here = self.module is not None or bool(self.record.select(kinds=('arrival',), limit=1))
            self.minigame_seen = 0 if not already_here and mg_count == 0 else (mg_count if not already_here else 0)
        elif mg_count < self.minigame_seen:
            self.minigame_seen = mg_count
        if mg and mg_count > self.minigame_seen:
            self.minigame_seen = mg_count
            note_text = minigame_line(mg, place.get('player') or '')
            if note_text:
                who_list = [place['player']] if isinstance(place.get('player'), str) and place['player'].strip() else []
                write('noted', note_text, 'saw', people=who_list, source=dict(minigame=dict(mg)))

        # Arriving somewhere.
        if module != self.module:
            last = self.record.select(kinds=('arrival',), limit=1)
            if not is_stunt_or_untitled(module, area) and not (self.module is None and last and last[0]['module'] == module):
                # The game's area names often carry the world already ("Taris - Upper City South").
                world = planet.removeprefix('the ').lower()
                where = area + (' on ' + planet if planet and world not in area.lower() else '') if area else (planet or module)
                write('arrival', 'Arrived at ' + where + '.', 'saw', people=names, source=dict(module=module))
            self.module = module
            self.fight, self.calm, self.line = None, 0, None
            self.said = set()
            self.last_other = None

        # Who is travelling with us.
        present = set(names)
        if self.party is not None and present != self.party:
            for name in sorted(present - self.party):
                write('party', name + ' joined the party.', 'saw', people=[name])
            for name in sorted(self.party - present):
                write('party', name + ' left the party.', 'saw', people=[name])
        self.party = present

        # What was said, from the game's own dialog log when the engine gives it: every line, the
        # player's chosen ones among them. What was said before they were there is not theirs to remember.
        near_objs = host.get('nearby') or []
        log = place.get('dialog') if isinstance(place.get('dialog'), dict) else None
        logged = log is not None and type(log.get('count')) is int
        if logged:
            count = log['count']
            lines = [line for line in (log.get('lines') or []) if isinstance(line, str)]
            if self.heard is None or count < self.heard:
                self.heard = count
            elif count > self.heard:
                fresh = lines[-min(count - self.heard, len(lines)):] if lines else []
                self.heard = count
                for line in ([] if self.muted else fresh):
                    speaker, found, words = line.partition(': ')
                    if not found:
                        speaker, words = 'Someone', line
                    words = ' '.join(words.split())[:500]
                    by_player = speaker == place.get('player')
                    if should_skip_witness_line(speaker, words, by_player=by_player, nearby=near_objs, party=party):
                        if not by_player:
                            self.last_other = None
                        continue
                    # The same line from the same mouth, again in the same place, is kept once. Seen in hidden games,
                    # 2026-11-16: Trask's lesson, replayed each time the conversation reopened, filled the record
                    # with the same three lines and pushed out what had really happened.
                    if words and speaker != self.own_name and (speaker, words) not in self.said:
                        self.said.add((speaker, words))
                        write('conversation', said_line(speaker, words, self.last_other if by_player else None), 'heard',
                              people=[speaker] + ([self.last_other] if by_player and self.last_other else []),
                              source=dict(log=count, by_player=by_player))
                        if not by_player and speaker != 'Someone':
                            self.last_other = speaker

        # Without that log: the line on the screen, heard once.
        talk = host.get('conversation')
        if logged:
            pass
        elif isinstance(talk, dict) and talk.get('text'):
            if str(talk.get('kind') or '').lower() == 'computer':
                self.last_other = None
            else:
                key = (talk.get('dialog'), talk.get('entry'))
                if key != self.line:
                    self.line = key
                    speaker = (by_id.get(talk.get('speakerId')) or {}).get('name') or talk.get('speaker') or 'Someone'
                    words = ' '.join(str(talk['text']).split())[:500]
                    by_player = speaker == place.get('player')
                    if should_skip_witness_line(speaker, words, by_player=by_player, nearby=near_objs, party=party):
                        if not by_player:
                            self.last_other = None
                    elif words and (speaker, words) not in self.said:
                        self.said.add((speaker, words))
                        write('conversation', said_line(speaker, words, self.last_other if by_player else None), 'heard',
                              people=[speaker] + ([self.last_other] if by_player and self.last_other else []),
                              source=dict(dialog=talk.get('dialog'), entry=talk.get('entry')))
                        if not by_player and speaker != 'Someone':
                            self.last_other = speaker
        elif not talk:
            self.line = None

        def down(creature):
            return bool(creature.get('dead') or (isinstance(creature.get('hp'), (int, float)) and creature['hp'] <= 0))

        def called(creature):
            """Who one of theirs is. Seen in a hidden game, 2026-11-14: the game renames a body "Remains", the
            companion's own included, so one who went down was written as "Remains fell during it"."""
            if creature is own:
                return self.own_name
            if not down(creature) and creature.get('name'):
                self.names[creature.get('id')] = creature['name']
            return self.names.get(creature.get('id')) or creature.get('name')

        # Levels gained, for the party and for the companion itself.
        for creature in party + ([own] if own else []):
            name, level = called(creature), creature.get('level')
            if not name or not isinstance(level, int):
                continue
            if name in self.levels and level > self.levels[name]:
                write('level', name + ' reached level ' + str(level) + '.', 'saw', people=[name])
            self.levels[name] = level

        # Fights: who we fought, who fell, how it ended.
        # A fight is theirs when one of the party or the companion is in it. The host's list of combat rounds holds
        # every fight in the area: a round counts only when someone of theirs is attacking or attacked in it. (Seen in
        # a hidden game, 2026-11-13: the first area has scripted duels in other rooms the whole time, so by the old
        # rule a fight was always on, none ever ended, and none was ever written down.)
        ours = {p.get('id') for p in party} | ({own_id} if own_id else set())
        rounds = [r for r in host.get('combat') or [] if isinstance(r, dict)]
        in_round = any(isinstance(a, dict) and (a.get('attacker') in ours or a.get('target') in ours)
                       for r in rounds for a in r.get('actions') or [])
        fighting = in_round or any(p.get('inCombat') for p in party) or bool(own and own.get('inCombat'))
        hostile = [o for o in nearby if o.get('type') == 'creature' and o.get('hostile')]

        def gone(creature):
            return bool(creature.get('dead') or (isinstance(creature.get('hp'), (int, float)) and creature['hp'] <= 0))
        # Who an enemy was is kept from when it was seen alive. Seen in a hidden game, 2026-11-14: the game renames
        # the dead "Remains" and keeps them in the list, so a soldier beaten was written down as "a Remains", and
        # an old body lying there would have been an enemy of the next fight.
        if len(self.known) > 400:
            self.known = {}
        for enemy in hostile:
            if not gone(enemy):
                self.known[enemy.get('id')] = enemy.get('name') or 'an enemy'
        if fighting and self.fight is None:
            self.fight = dict(enemies={}, involved=set(), defeated=set(), fell=set())
        if self.fight is not None:
            for enemy in hostile:
                if enemy.get('id') in self.known:
                    self.fight['enemies'].setdefault(enemy.get('id'), self.known[enemy.get('id')])
            # Which of them the fight was with: those who struck at one of theirs or were struck by one. The others
            # who happen to be hostile nearby (the first area has duels in other rooms the whole time) were not in it.
            for action in (a for r in rounds for a in r.get('actions') or [] if isinstance(a, dict)):
                if action.get('attacker') in ours:
                    self.fight['involved'].add(action.get('target'))
                if action.get('target') in ours:
                    self.fight['involved'].add(action.get('attacker'))
            self.fight['involved'] |= {o.get('id') for o in hostile if o.get('attackTarget') in ours}
            self.fight['involved'] |= {c.get('attackTarget') for c in party + ([own] if own else []) if c.get('attackTarget')}
            for enemy_id in list(self.fight['enemies']):
                seen = by_id.get(enemy_id)
                if seen is not None and gone(seen):
                    self.fight['defeated'].add(enemy_id)
            for creature in party + ([own] if own else []):
                name, fallen = called(creature), down(creature)
                if name and fallen and name not in self.down:
                    self.down.add(name)
                    self.fight['fell'].add(name)
                    write('fell', name + ' went down in the fight.', 'saw', people=[name])
                elif name and not fallen:
                    self.down.discard(name)
            self.calm = 0 if fighting else self.calm + 1
            if self.calm >= CALM_SECONDS:
                # With no sign of who was in it (an engine that reports no rounds), everyone hostile who was there.
                theirs = [i for i in self.fight['enemies'] if i in self.fight['involved']] or list(self.fight['enemies'])
                enemies = Counter(self.fight['enemies'][i] for i in theirs)
                defeated = Counter(self.fight['enemies'][i] for i in theirs if i in self.fight['defeated'])
                for beaten in self.fight['defeated']:
                    self.known.pop(beaten, None)   # what is left of them is no enemy of the next fight
                if enemies:
                    text = 'Fought ' + _named(enemies) + (' at ' + area if area else '') + '.'
                    if defeated and sum(defeated.values()) == sum(enemies.values()):
                        text += ' All of them went down.'
                    elif defeated:
                        text += ' ' + _named(defeated)[0].upper() + _named(defeated)[1:] + ' went down.'   # their names keep their capitals
                    # Who did not go down is said too. Seen in the hidden-game explorer on gpt-oss-120b, 2026-11-22: told
                    # "Fought a War Droid Mark I and a Kinrath. A Kinrath went down.", their view after the fight and then
                    # their account both had the droid taken down as well.
                    standing = enemies - defeated
                    if standing and defeated:
                        text += ' ' + _named(standing)[0].upper() + _named(standing)[1:] + ' did not go down.'
                    elif standing:
                        text += ' None of them went down.'
                else:
                    text = 'There was a fight' + (' at ' + area if area else '') + '.'
                if self.fight['fell']:
                    text += ' ' + ' and '.join(sorted(self.fight['fell'])) + ' fell during it.'
                else:
                    # Said outright, whose side it was. Seen 2026-11-22 in the hidden-game explorer on gpt-oss-120b: with
                    # nothing said of the party after "All of them went down.", their account was "no one fell", which
                    # a listener reads as no enemy fell either.
                    text += ' None of the party went down.'
                leader = by_id.get(host.get('leader'))
                if leader and isinstance(leader.get('hp'), (int, float)) and leader.get('maxhp'):
                    text += f" {leader.get('name', 'The leader')} came out of it {looks(leader['hp'], leader['maxhp'])}."
                leader_name = (leader or {}).get('name') or ''
                others = [n for n in names if n and n != leader_name][:6]
                write('fight', text, 'saw', people=list(enemies)[:8],
                      source=dict(enemies=sum(enemies.values()), defeated=sum(defeated.values()), beaten=dict(defeated),
                                  fell=sorted(self.fight['fell']), leader=leader_name,
                                  **(dict(party=others) if others else {})))
                self.fight, self.calm = None, 0
        return written


def said_line(speaker, words, to=None):
    """'Kaela said to Marek Vossen: "[Pay him] Fine."', or 'Marek Vossen said: "..."' when it was not said to anyone
    known."""
    return speaker + (' said to ' + to if to else ' said') + ': "' + words + '"'


def minigame_line(mg, player=''):
    """Factual 'noted' summary for a completed Swoop heat or Ebon Hawk turret skirmish (F9)."""
    if not isinstance(mg, dict):
        return ''
    kind = str(mg.get('kind') or '').lower()
    who = ' '.join(str(player or '').split()) or 'The party'
    mg_mod = str(mg.get('module') or '').lower()
    world = planet_of(mg_mod)
    on_world = f' on {world}' if world and not world.startswith('the ') else (f' aboard {world}' if world else '')
    finished = bool(mg.get('finished'))
    outcome = str(mg.get('outcome') or '').lower()
    elapsed = mg.get('elapsed')
    if kind == 'swoop':
        if finished and outcome != 'crashed':
            if isinstance(elapsed, (int, float)) and elapsed > 0:
                return f'{who} finished a swoop race heat{on_world} in {float(elapsed):.2f} seconds.'
            return f'{who} finished a swoop race heat{on_world}.'
        return f'{who} crashed out of a swoop race heat{on_world}.'
    if kind == 'turret':
        if finished and not any(bad in outcome for bad in ('destroy', 'lost', 'fail', 'dead')):
            return f"{who} fought off the attacking Sith fighters from the Ebon Hawk's turret."
        return 'The Ebon Hawk took heavy fire during a Sith fighter ambush.'
    return ''
