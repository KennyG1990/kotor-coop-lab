"""One game-control owner, optional Player2 decisions, deterministic intent execution."""
from concurrent.futures import ThreadPoolExecutor
import copy
import json
import math
import queue
import random
import re
import threading
import time

from .build import (HANDED_SECONDS, SKILL_NAMES, looked_over, worn, gear_line, gear_stamp, legal_gear_changes, legal_level_choice, level_line,
                    plain_gear_changes, trained_in, wearable)
from .budget import OverBudget, day_budget
from . import settings as mod_settings
from .settings_page import SettingsPage
from .engine import GameBridge, say
from . import goal as goals
from . import banter
from . import bench
from . import bouts
from . import conviction
from . import epilogue
from . import force_bond
from . import heal
from . import interject
from . import jedi
from . import legends
from . import letters
from . import milestones
from . import pack_ui
from . import party_views
from . import prep
from . import quest_journal
from . import retire
from . import scout
from . import stealth
from . import trade
from . import voice as voices
from . import diary as diaries
from . import loyalty as loyalties
from . import quest as quests
from . import fight as fighting
from . import arms
from . import discipline as disciplines
from . import focus
from . import loot
from . import thread as threads
from .life import CHAPTER_KEYS, fallback_chapter, journal, next_step, record_text, roll_hidden, unwritten
from . import duel as duels
from . import pazaak as pazaaks
from .persona import SINCE_MOST, INTRODUCTION, body_line, bond_seen, hurried, others_with_them, past_companions, pressing, remember_past, resolve_creation, why_not
from .playtest_guard import is_area_loot_order, unchecked_unlocked_containers
from . import promise as promises
from .player2 import EMBED_MODEL, SAFE_KINDS, Player2Client, Player2Error, take_task, take_then, validate_decision
from .profile import GOAL_SLOTS
from .profile import (ANSWERS_DEFAULT, ASK_COSTLY, ASK_OWED, DEBT_TELLS, SMALL_THINGS, FORCED_MIND_STEP, LOW_TRUST, OWNED_UP_STEP, REGARD_STEP, TRUST_STEP, debt, depth_of, glad,
                      lingering)
from .reader import plan_from_reading, telling_words
from . import talk as talking
from .recall import VectorIndex, label, plan_from_words, remember_for, search, unit
from .timeline import Timeline, what_happened
from .record import Record, planet_of
from .witness import Witness
from .outage import Outage


# How far one witnessed event can move the companion's stand between light and dark, on the game's
# scale of 100. The model says how deep an event went; these numbers are the rule it is held to.
# They are first settings, to be confirmed by the owner.
LEVEL_RETRY_SECONDS=2  # how often a level already decided on is tried again while the game is not allowing it
# The host's answers that mean "not at this moment", not "not these picks". Seen with Player2 answering, 2026-11-15:
# with their body out of the world for a scene the host said no_slot; that was taken for a refusal, their decision
# was thrown away and they were asked again, and chose differently.
LEVEL_NOT_NOW=('no_slot','actor_unavailable','busy','the_host_did_not_answer','the_request_was_not_sent')
FIGHT_VIEW_SECONDS=60  # they form a view of at most one fight in this long; fights that end sooner pass without one
# Speaking first. Something gives them an opening; whether they take it is chance, then theirs to decide (they may
# still say nothing). The owner's numbers to change: how likely each opening is to be taken up, how long after
# anything was last said between them before they may speak unasked, how long a silence is an opening, and how
# long after the player stops talking to someone else before it counts as over.
OPENING_CHANCE=dict(overheard=0.6,arrival=0.5,silence=0.2)   # silence lowered from 0.35 by the owner, 2026-11-12
# Time with them in the game is counted in their profile (a mood fades by it). A gap longer than this between two
# looks is not play (the program slept, or was stopped in a debugger), and the count is saved this often.
PLAY_TICK_MOST=5
PLAY_SAVE_SECONDS=30
OPENING_COOLDOWN=90
# A talk aboard (approved idea 5): on the Ebon Hawk, between worlds, one companion turns to the other about what they
# have just been through. The ship is this one module; the other ebo_ modules are the game's own cutscenes.
SHIP_MODULE='ebo_m12aa'
SHIP_KINDS=('fight','fell','conversation','opinion','noted','party','arrival')
SHIP_CHANCE=0.8                     # a boarding with something behind it is not always talked over
LOYALTY_RETRY=120                   # seconds before how far they would go is asked again, after a failure
SHIP_SETTLE=8                      # seconds aboard before one of them turns to the other
# The owner's rule (2026-11-12): they start talking, unasked, no more than once in this long, unless something
# has just happened that changed their view of the player substantially. "Substantially" is read from their own
# judgement of it: it mattered to them as much as anything can (3 of 3), or it shook where they stand.
UNPROMPTED_SECONDS=3600
# What the player says to the companion counts for the player, as a choice counts in any of the game's own
# conversations (the owner's rule, 2026-11-12). Three things, each already measured on the free model:
# - the reader's first reading of the line is the trigger: only a line read as pressure (a threat, an insult,
#   intimidation) or as an offer is weighed at all. It read eight threats of eight as pressure, and ordinary
#   orders and reported speech as something else;
# - a small call of its own then weighs that one line (threat, threat to their life, kindness, sacrifice, or
#   nothing). It weighed eight threats of eight and four kindnesses of four rightly; asked of every line it also
#   called two plain orders threats, which is why it is not asked of every line;
# - a threat they laughed at is not counted, and a threat said lightly (a jest) is counted only if it hurt them.
# The game's own script for such a choice then moves the player. Words alone never run the game's largest step,
# and talk moves the player one way no more than once in TALK_DEED_SECONDS.
TALK_DEED_SCRIPT=dict(threat='k_act_darksml',death_threat='k_act_darkmed',kindness='k_act_lightsml',sacrifice='k_act_lightmed',
                      jest='k_act_darksml')
TALK_DEED_SIDE=dict(threat='dark',death_threat='dark',kindness='light',sacrifice='light',jest='dark')
TALK_DEED_HURT=('stung','uneasy')                        # a jest counts only when it landed like this
TALK_DEED_TRIGGER=dict(pressure='dark',offer='light')   # the reader's reading of the attempt -> the side it may count for
TALK_DEED_LAUGHED=('pleased','warmed')                   # a "threat" that landed like this was a joke between them
TALK_DEED_SECONDS=300
# Several actions in one reply (the owner's ruling, 2026-11-12): the first is sent to the game at once, the next
# when the one before is done. If one fails, the rest are dropped and they are told what happened.
NOTICE_SECONDS=6       # how long one notice stays on the game's screen before the next may follow
# What a goal met moves between the two (goal.py). Brought to the place they had set their heart on, they owe their
# partner for it; fights come through side by side earn trust. Fixed steps, each kept with its cause.
GOAL_OWED=2
QUEST_OWED=2           # what their partner going where their own questions led is owed, once it is settled
QUEST_DUE_SECONDS=300  # a quest they have decided on waits this long for them to be free to choose its leads
# Choices nobody prompted (night-run queue item 4): what is looked up for them, by meaning, besides the newest notes.
LEVEL_SITUATION=('What I have learned I need to get better at: what my partner asked of how I train or fight or what '
                 'I should learn, lessons from fights and duels, and skills or powers I lacked when they were needed.')
GEAR_SITUATION=('What I should wear, carry or fight with: weapons, armour and things my partner gave me or asked me to '
                'use, and how fights went with what I had.')
SITUATION_MOST=6   # memories found for such a choice
NOTES_NEWEST=3     # and the newest of their own notes, whatever they are about
APPRAISE_AGAIN_SECONDS=20   # a view of a fight or a deed turned away for the minute's room: asked again after this
APPRAISE_KEEP_SECONDS=180   # and kept that long from when it was first turned away; after that the moment has passed
QUEST_AGAIN_SECONDS=20   # the choosing, or what the end of it changed in them, turned away for the minute's room: asked again after this
GOAL_TRUST=3
GOAL_REGARD=3
GOAL_REST_MINUTES=10    # of play, after a want is met, before anything gives rise to another
GOAL_QUIET_MINUTES=12   # of play with nothing set their heart on and nothing giving rise to it: one comes by itself
GOAL_DUE_SECONDS=120    # a want that has arisen waits this long for them to be free to say why; then it passes
GOAL_APART_MINUTES=5    # of play between one want coming to them and the next: two do not come at once
THREAD_TRUST=4          # what learning the whole of the hidden answer beside their partner earns, with its cause
# Seen in a hidden game, 2026-11-14: the game reports the new world while its screen is still black, and a notice
# shown then is over before the player can see anything. A goal met by arriving is told, and spoken of, this long after.
ARRIVAL_SETTLE=5
NOTICES_KEPT=6         # notices waiting their turn; older ones are let go
TALK_CLICK_KEPT=20     # seconds a click on them is kept while they are busy; after that it is no longer wanted
WEAR_TRIES=4           # times a thing the player chose for them is tried before it is left in their bag
WEAR_AGAIN=3           # seconds between those tries
PLAN_REACH=2.5         # paces: within this of a thing, they have reached it
PLAN_REACH_SOMEONE=3.5 # and of a person, who is not walked into (seen in a hidden game: they stop 2.6 from Trask)
PLAN_STEP_SECONDS=12   # what a step may take, beyond a second for every pace it was away
# A job they have taken on is carried forward a set of steps at a time: after each set they are told what came of
# it and set the next. It ends when they say it is done, when a step fails, when their partner has them stop or
# gives a new order, when they leave the area, and in any case after this many sets, so that nothing runs for ever.
TASK_ROUNDS=6
# A lie found out later. What they have seen and heard is set against what they were told and took on trust, by a
# small call of its own: only when there is something new to set against it, and no more often than this.
FOUND_OUT_SECONDS=45
FOUND_OUT_KINDS=('conversation','fight','fell')   # what the game showed them of the player: words to others, and deeds
TASK_MARK='Your job is still:'
# Their autobiography is written in the background, one small call at a time, never while they are answering.
LIFE_PACE_SECONDS=60   # between one piece of their life and the next
LIFE_THINK_QUIET=30    # quiet seconds after player/companion speech before starting life background work
LIFE_TRIES=3           # a piece the model cannot write this many times is left as its plain bones
SILENCE_SECONDS=240
OVERHEARD_SETTLE=6
CHANGED_STEP=10       # an event they could not live through and stay the same
TROUBLED_STEP=5       # the last of several events that each left a mark
TROUBLES_TO_MOVE=3    # how many such marks, leaning the same way, before the stand moves


# How often the game's chat is looked at for something the player has typed. It was two seconds,
# which alone put up to two seconds in front of every reply.
CHAT_LOOK_SECONDS=0.5


def new_chat_lines(previous,current):
    """The lines in the chat that were not there at the last look. previous None means there has been
    no look yet, so nothing counts as new; an empty previous means the chat was empty at the last
    look, so everything in it now is new (the first thing said in a session must not be lost)."""
    if previous is None:
        return []
    for count in range(min(len(previous),len(current)),0,-1):
        if previous[-count:]==current[:count]:
            return current[count:]
    return current


# What the game says when it cannot take an action yet: their body is away for a moment, or the host is paused or
# in a menu. Such an action is held and done once it can be (Controller._carry_out_held), for so long.
HELD_ACTIONS = ('Intent remembered', 'Intent deferred')
TOLD_IF_REFUSED = ('gift', 'duel', 'pazaak', 'use_item', 'use_power', 'stealth', 'upgrade', 'shop')   # refused as they set about it: they are told, so they do not speak as if it was done
HELD_SECONDS = 90
# What the game says when their body has just left the world for a scene of its own: held, as above.
AWAY_REFUSALS = ("that player's character is not here",)
# What happened around them since they last spoke, put with the player's next line (persona.since_note): the kinds,
# and how many of the newest entries are looked at for it.
KNOWN_PEOPLE = 6        # people around them or named, whose place in their record is shown (_known)
KNOWN_LINES = 2         # lines of the record about each
KNOWN_LINE_CHARS = 220  # each cut to this (seen 2026-11-23 in the trace: the section ran a median 6,032 characters)
KNOWN_CHARS = 1200      # and all of them together
EVIDENCE_LINES = 4      # memories that bear on a life call's own situation, at most (_evidenced)
EVIDENCE_CHARS = 900    # and their size
SINCE_KINDS = ('arrival', 'fight', 'fell', 'party', 'conversation')


def player_words(text):
    """What someone typed, with square brackets turned into round ones.

    A line in square brackets is the game's own note to the companion ("[The player has just handed you ...]"), and
    typed chat reaches the companion on the same channel. A player's "[smiles]" or "[OOC]" is still read as theirs, and
    nothing they type can pass for the game speaking (AiLive's memory audit #884 found the same forgery)."""
    return str(text).replace('[', '(').replace(']', ')')


# What an opening of theirs was about, as their own history keeps it. Every kind of opening has one (seen 2026-11-18
# on gpt-oss-120b: a quest decided on was said aloud, then KeyError('quest') before it was kept).
OPENED_ABOUT = dict(overheard='what you had just heard', arrival='the place you had come to', silence='the quiet',
                    found_out='something they had told you that you had found to be untrue',
                    goal='something you had set your heart on, now done',
                    want='something that had just come to matter to you',
                    thread='something you had just learned about your own past',
                    quest='going after the rest of what happened in your own past',
                    milestone='what the two of you have just come through')
SINCE_LOOK = 12
BODY_TAG = 'body bag'   # the game's own tag for what is left where someone died
DUEL_LOOK = 1.0          # how often a duel's standing is asked of the game
LESSON_AFTER = 20        # seconds after a duel before they are asked what they take from it
HAND_BACK_SECONDS = 15   # the empty-hand reflex waits this long while a thing in their hand is handed back


HELD_WAIT=20   # seconds the reply waits for the verdict begun beside the reading, once that reading is back
THINKING_NOTICE_SECONDS = 4.0

_HELD_BESIDE_RE = re.compile(
    r'(\([^)]{6,}\)|\*[^*]{4,}\*|\b(?:narrator|system\s+note|game\s+note|credits?|pazaak|'
    r'(?:gave|given|handed|lent|paid|sent)\s+(?:you|me|them)|won\s+off|owe\s+me|you\s+owe|give\s+back)\b)',
    re.I,
)

_SPATIAL_CLAIM_RE = re.compile(r'\b(here|this ship|this room|aboard|around here|in this place)\b', re.I)
_RALLYING_PEP_RE = re.compile(r"\b(only survivors|job to survive|make it out|stay alive|nobody else left|got this)\b", re.I)


def _is_non_factual_claim(line, read_kind=''):
    """True for offers or figurative survival/rallying pep-talk that should never be stored as factual claims to debunk."""
    if read_kind == 'offer':
        return True
    s = ' '.join(str(line or '').split())
    if _RALLYING_PEP_RE.search(s) and len(s.split()) <= 26:
        return True
    return False


def _claim_active_here(claim_entry, cur_module):
    """Filter out location-bound spatial remarks (`here`, `this ship`, etc.) once the party has travelled to another planet/ship."""
    raw = str(claim_entry.get('line') or '')
    c_mod = str(claim_entry.get('module') or '').strip().lower()
    cur = str(cur_module or '').strip().lower()
    if c_mod and cur and c_mod[:3] != cur[:3] and _SPATIAL_CLAIM_RE.search(raw):
        return False
    return True


class Controller:
    def __init__(self,root,profile,*,bridge=None,client_factory=Player2Client,company=None,voice_client=None):
        """company: what this companion shares with another one in the same game (company.py): who answers the
        player, hearing each other, and one limit on Player2 calls for both. None for a companion on its own."""
        self.profile=profile
        self.bridge=bridge or GameBridge(root,profile)
        self.company=company
        self._known_partner=''
        self.peer_waiting=[]
        self.duel=None                      # a duel they are in: dict(a, b, against, started, mine, last_look)
        self.pazaak=None                    # a game of pazaak they are playing: dict(partner, calls, pending, last_look, ...)
        self.lesson_due=None                # (when, what happened, against, won): the lesson they are to take from one
        self.lesson_pending=None
        self.diary_pending=None             # (future, whose, newest record entry it covers, where, epoch): an entry being written
        self.diary_last=None                # when the last entry was written, or when they were first seen here
        self.party_view_pending=None        # (future, whose, member, upto, module, epoch): an earned party view being formed
        self.party_view_after=0.0           # real-time pacing before another party view is tried
        self.conviction_pending=None        # (future, whose, line, partner, module, epoch): conviction Persuade check
        self.bench_session=None             # active workbench upgrade session (bench.py)
        self.trade_session=None             # active player-initiated merchant session (trade.py)
        self.loyalty_pending=None           # (future, whose, band, epoch): how far they would go for their partner, being settled
        self.loyalty_tried=float('-inf')
        self.quest_due=None                 # (offered leads, until): they have decided to go after the rest
        self.quest_pending=None             # (future, whose, epoch): the leads being chosen
        self.change_pending=None            # (future, whose, epoch): what following it to the end changed in them
        self.change_again=self.quest_again=None   # when to ask again, after the minute's room turned one away
        self.quest_rng=random.SystemRandom()
        live_default=client_factory is Player2Client
        if live_default:
            # The model service chosen in this program's own settings (backend.py), read under its root.
            client_factory=lambda game_id:Player2Client(game_id,root=root)  # noqa: E731
        if company is not None and company.budget is not None:
            made=client_factory
            client_factory=lambda game_id:self._own_limits(company.budget).guard(made(game_id),self.profile.snapshot()['name'])  # noqa: E731
        else:
            # On their own too, every real call draws on the day's allowance (the owner, 2026-11-16: under 200 joules a
            # day). A stand-in for Player2 in a test does not.
            made=client_factory

            def client_factory(game_id):
                client=made(game_id)
                if getattr(client,'live',False) and not getattr(client,'budget',None):
                    client=self._own_limits(day_budget(root)).guard(client,self.profile.snapshot()['name'])
                return client
        # When the model service stops answering, the player is told in the game (outage.py). Two companions in one
        # game share one watcher, so the player is told once.
        self.outage=(getattr(company,'outage',None) if company is not None else None) or Outage()
        if company is not None:
            company.outage=self.outage
        watched=client_factory

        def client_factory(game_id):
            return self.outage.watch(watched(game_id))
        self.client_factory=client_factory
        self.root=root
        # Whether calls go to the real Player2 (the shared day's budget then shows on the Options page).
        self.client_factory_live=company is None and live_default
        self.voice=voices.VoiceRuntime(client=voice_client,enabled=bool(live_default or voice_client is not None))
        self.settings_page=None
        self.queue=queue.Queue(maxsize=24)
        self.lock=threading.RLock()
        self.stop_event=threading.Event()
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-text')
        self.pending=None
        self._thinking_noticed=False
        self.epoch=0
        self.intent=dict(kind='wait',target_id=None,skill=None)
        self.explicit_wait=False
        self.area_sweep_ids=set()
        self.area_sweep_active=False
        self.previous_chat=None
        self.last_observe=self.last_chat=self.last_think=0
        self.health_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-health')
        self.health_pending=None
        self.last_health=float('-inf')
        # Memory: the record of the journey, opened on first use beside the profile.
        self.record=None
        self.witness=None
        self.vector_index=VectorIndex()
        self.memory_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-memory')
        # An answer begun while the line is still being read (see _think). Its own worker, so the two overlap.
        self.early_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-early')
        self.held_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-held')
        self.life_executor=ThreadPoolExecutor(max_workers=2,thread_name_prefix='player2-life')
        # A pazaak move has its own worker: queued behind a background call, it came back after the game's own wait
        # had played the turn (seen 2026-11-17, 7 of 11 turns).
        self.table_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-table')
        self.life_pending=None              # (future, what is being written, whose life)
        self.last_life=float('-inf')
        self.life_tries={}
        self.life_roll=None                 # set in tests: whether the life about to begin is a Force-sensitive one
        self.held_at=None                   # since when their body has been out of the world, or the game not letting anyone act
        self.making=None                    # the companion being made on the game's own screen: dict(step, picked, rows, opened), or None
        self.ask_read=None                  # (line, the reader's reading of it, how much it asked of them)
        self.favour_due=0                   # their partner has called in a debt: how many more of their lines it holds for
        self.make_in_game=False             # whether one with no character yet is made that way, once the game is in play
        self.last_making=float('-inf')
        self.last_arrival=float('-inf')     # when they were last asked to walk in by themselves
        self.hinted=False                   # whether the player has been shown how to talk to them, this launch
        self.bond_shown=None                # how things stood between the two when the player was last told
        self.to_tell=[]                     # notices waiting their turn on the game's screen, one line each
        self.notice_after=0.0               # no new notice before this: the last one is still on the screen
        self.last_goal_try=float('-inf')    # when they were last asked why their goal matters to them
        self.goal_rng=random.SystemRandom() # what chooses their goal (set in tests)
        self.thread_rng=random.SystemRandom()   # what rolls whether a moment brings them a piece of the hidden answer
        self.jedi_rng=random.SystemRandom() # what rolls Force-sensitivity and per-level Force lessons (jedi.py)
        self.jedi_was_fighting=False
        self.jedi_convo_seq=0
        self.goal_to_say=[]                 # openings they are owed to speak of what is theirs (a want come to them or met, something learned)
        self.last_thread_try=float('-inf')  # when the hidden answer of their life was last asked for
        self.appraise_again=None   # a view they had no room in the minute to form, waiting to be asked again
        self.goal_due=None                  # a want that has arisen and waits for them to be free to say why it matters
        self.told_pending=None              # (future, the want's birth) while it is being read whether they have told it
        self.refusals=[]                    # (future, what was asked) while it is being read whether they refused it
        self.post_turns=[]                  # (future, epoch, whose, before, message, reply, intent, played) async slim classifiers
        self.timeline=None                  # their state at each point of the journey, opened on first use beside the profile
        self.body_seen=None                 # their own character file as last kept: (whose, when it was written)
        self.mark_refused=False             # an engine that reports a mark on its saves but would not take ours
        self.out_for_journey=False          # they stepped out because the game stood where nobody was with the player yet
        self.journey_turning=False          # they are being put back just now: where the game stands is not looked at again meanwhile
        self.last_place_look=0.0            # when the game was last asked where it stands with nobody of ours in it
        self.goal_seen=None                 # how things stood at their last look: what has changed since may give rise to one
        self.goal_quiet_from=None           # seconds of play when they were first here, introduced, with nothing set their heart on
        self.task=profile.snapshot().get('task')   # the job they have taken on, as their profile keeps it (None for none)
        self.attempt_suffix=None            # what the next "what happened" asks of them, when not the usual
        self.attempt_of_list=False          # whether what is waiting to be told them is how a list of theirs ended
        self.held_intent=None               # (intent, when): what they agreed to do while their body was away or the game
                                            # was paused; it is done once they can, or they are told it lapsed
        self.to_wear=[]                     # things handed over that the player chose for them to put on (_wear_handed)
        self.heal_after=0                   # no one is seen to again before this (heal.AGAIN)
        self.force_heal_after=0             # no automatic Force recovery again before this (prep.FORCE_HEAL_AGAIN)
        self.fight_set=None                 # (their body, how they fight) as last asked of the game (_fight_mode)
        self.heal_since=None                # (whose wound, when it was first seen) while the game's brain may see to it
        self.fight_pause=0                  # until then the game's brain is off duty: they are using something themselves
        self.style_future=None              # their way of fighting, while it is being stated (fight.py)
        self.discipline_future=None         # what they fight with, while it is being stated (discipline.py)
        self.discipline_tried=float('-inf')
        self.alignment_seen=None            # (when, the game's measure of them) for the holds by side
        self.style_stamp=None               # what they could fight with when it was last stated
        self.style_tried=float('-inf')
        self.fight_used_now=None                # what the game queued for them in the fight now on: dict(feats, powers, items)
        self.item_names={}                  # names of things they have carried, for one used up since
        self.gear_asked=None                # what their partner said next after handing them a thing (_maybe_gear)
        self.handed_at=None                 # when they were last handed a thing; cleared once that has been put to them
        self.gear_look_asked=False          # the look over what they carry now under way was because of what was said
        self.heal_tried=None                # (thing, whose body, their health then): what was last used, to see that it helped
        self.heal_useless=set()             # things the game sorts as healing that did nothing for a wound
        self.plan=[]                        # the steps still to come of a list of actions they set themselves
        self.plan_done=[]                   # what came of the steps so far, in words
        self.step=None                      # the step of that list now being carried out
        self.life_first=None                # a chapter the player asked about before it was written: it is written next
        self.life_recalled=None             # (the player's line, the chapters of their life that came back for it)
        self.life_sides=[]                  # (future, 'asked'|'told', whose and what): small questions being answered
        self.index_pending=None
        self.last_index=0
        self.last_recalled=0
        self.last_level_try=float('-inf')
        # A level they have decided on but could not take at that moment: (their name, the level, their picks, a note).
        # The game lets a level be taken only between conversations and fights, and that comes and goes within
        # seconds; their answer takes longer than that to arrive. It is kept and taken when the game allows.
        self.level_decided=None
        # Equipment: what the engine last reported, and the arrangement they last made up their mind about.
        self.gear_tick_seen=None
        self.gear_considered=None
        self.last_gear_try=float('-inf')
        self.last_bag=float('-inf')
        # Player2 off means the seat is a person's: the companion leaves, and comes back when it is turned on.
        self.away=False
        self.returning=False
        # The reader: whether they have already asked what was meant in this exchange.
        self.asked_meaning=False
        # What the player said while the companion was busy. It waits its turn; it is never dropped.
        self.unanswered=[]
        # The conversation on the game's own screen: None, or where it stands (see _talk_turn).
        self.talk=None
        self.talk_seen=0
        self.talk_wanted=None               # when a click on them was first seen that could not be answered yet
        self.talk_marked=False
        self.talk_client_id=None
        self.recent_talk_labels=[]
        # Their stand between light and dark: where the game last put the player, and when they were last asked.
        self.partner_stood=None
        self.fight_seen=None                # the newest fight in their record that has been looked at (None: not yet here)
        self.last_fight_view=float('-inf')
        self.chance=random.random           # the roll for an opening to speak; replaced in tests
        self.last_spoken=None               # when anything was last said between them (None: not since they got here)
        self.last_unprompted=float('-inf')  # when they last began talking without being spoken to
        self.last_talk_deed=dict(dark=float('-inf'),light=float('-inf'))
        self.attempt_read=None              # (line, the reader's reading of what the player was attempting with it, whether it stated a fact)
        self.found_pending=None             # (future, the things they took on trust that were put to it, whose)
        self.found_seen=None                # the newest thing they had witnessed when that was last asked
        self.last_found=float('-inf')
        self.found_to_raise=None            # a lie they have just found out, which they may bring up themselves
        self.deed_pending=None              # (future, line, side it may count for, how it landed): a line being weighed
        self.own_shift_until=float('-inf')  # until then, a move of the player's alignment is one their own words caused
        self.ship_boarding=None             # (the newest arrival aboard the ship already looked at, when it was first seen)
        self.ship_mark=None                 # the newest record entry there was at the last talk aboard (or when they came)
        self.arrival_seen=None              # the newest arrival and the newest overheard line already looked at
        self.heard_seen=None
        self.heard_latest=(None,0.0)        # the newest overheard line, and when it was first noticed
        self.spoke_mark=None                # the newest record entry there was when they last answered their partner
        self.bodies_seen=set()              # the bodies near them they have already been told of
        self.live_names={}                  # id -> name of creatures seen alive, before death renames them "Remains"
        self.fresh_bodies=[]                # bodies newly seen on ticks before the next chat reply drains them
        self.body_module=None
        self.scout_state=scout.new_state()  # spotted hazards already pinged in this module (scout.py)
        self.last_silence=float('-inf')
        self.last_play_tick=None            # when the play clock last looked
        self.played_unsaved=0.0             # seconds of play not yet written to their profile
        self.last_stand_try=float('-inf')
        self.last_nature_try=float('-inf')
        # Their own sheet as last read from the game, kept across the moments their body is away.
        self.own_seen=None
        self.state=dict(reading='',gear=None,host_items=None,level_options=None,mode='off',autonomy=False,busy=False,connected=False,player2='Not checked yet.',memory='Nothing remembered yet.',
                        last_action='Not connected; the existing demo is untouched.',error='',context={})
        self.thread=threading.Thread(target=self.run,name='companion-control',daemon=True)

    def start(self):
        self.thread.start()

    def snapshot(self):
        with self.lock:
            result=copy.deepcopy(self.state)
        result['profile']=self.profile.snapshot()
        life=result['profile'].get('life')
        # The panel is told only how much of their life has been written. What it says is theirs to tell, and
        # what is hidden about it never leaves the profile.
        # the journal: only what they have told the player of it, in their own words
        result['profile'].pop('_jedi_roll',None)
        result['profile']['jedi']=jedi.panel_view(result['profile'].get('jedi'))
        result['profile']['force_bond']=force_bond.panel_view(result['profile'].get('force_bond'))
        result['profile']['life']=dict(written=len(life.get('chapters') or {}),of=len(CHAPTER_KEYS),
                                       journal=journal(result['profile'])) if isinstance(life,dict) else None
        result['profile']['bond_words']=bond_seen(result['profile'].get('bond'))  # for the panel; worked out, not saved
        mood=(result['profile'].get('inner'),result['profile'].get('nature'),result['profile'].get('played'))
        result['profile']['still_sore']=lingering(*mood)  # for the panel; worked out, not saved
        result['profile']['still_glad']=None if result['profile']['still_sore'] else glad(*mood)
        result['past_gallery']=retire.load_gallery(self.profile.path.parent)
        result['voice']=self.voice.panel_state(result['profile'])
        try:
            from . import backend, openrouter_catalog
            prov=backend.provider(self.root)
            _,mod_name=backend.openrouter_choice(self.root)
            spend_text=openrouter_catalog.spend_summary(self.root).get('text','') if prov=='openrouter' else ''
            result['ai_service']=dict(provider=prov,model=mod_name,spend_text=spend_text)
        except Exception:
            result['ai_service']=dict(provider='player2',model='',spend_text='')
        return result

    def submit(self,verb,payload=None):
        if verb not in ('configure','mode','connect','chat','autonomy','create','give','equip','level','make_in_game',
                        'stt_start','stt_stop','stt_cancel','tts_stop'):
            raise ValueError('Unknown companion action.')
        self.queue.put_nowait((verb,payload))

    def _set(self,**changes):
        with self.lock:
            self.state.update(changes)

    def _chat(self,message,talk=None):
        """Ask for the companion's reply to a line. talk: what the conversation screen adds to this turn
        (dict(note=..., pick=bool)); the reply then comes with options for the screen."""
        if self.state['mode']!='player2':
            raise ValueError('Select Player2 control before sending a message.')
        if self.pending:
            raise ValueError('The companion is still answering the previous message.')
        if not isinstance(message,str) or not 1<=len(message.strip())<=2000:
            raise ValueError('Message must contain 1-2000 characters.')
        profile=self.profile.snapshot()
        read=getattr(self.bridge,'gear',None)
        if read is not None and self.bridge.guest:
            # What they carry is read afresh for every answer. Seen with Player2 answering on Haiku, 2026-11-15: a
            # pistol handed to them a moment before was in their bag, but their view of it was older, and asked for
            # it back they said, truthfully by what they were shown, that they did not have it.
            try:
                seen=read()
            except Exception:
                seen=None
            if seen:
                self._set(gear=seen)
        if (not message.startswith('[') and profile.get('equipment','companion')=='companion'
                and self.handed_at is not None and time.monotonic()-self.handed_at<HANDED_SECONDS):
            # They were handed something a moment ago, and what they wear is theirs to settle, apart from talk. What
            # their partner says next is put to them when they look over what they carry (_maybe_gear). Once: seen
            # in a hidden game, 2026-11-15, when it was every line, they spoke of their sidearm after each answer.
            self.gear_asked=' '.join(message.split())[:240]
            self.handed_at=None
        client=self.client_factory(profile['game_client_id'])
        context=copy.deepcopy(self.state['context'])
        context['custom_skill_controls_available']=bool(profile['actual_build'] and
            profile['actual_build'].get('custom_skills_supported'))
        if talk:
            context['_recent_option_labels']=list(getattr(self,'recent_talk_labels',()) or ())
        future=self.executor.submit(self._think,client,profile,message,context,talk)
        self.pending=(future,self.epoch,message)
        self._thinking_noticed=False
        self.last_think=time.monotonic()
        if not message.startswith('['):
            self.last_spoken=self.last_think  # the player spoke: no opening to speak first for a while
        self._set(busy=True,error='')

    # Memory

    def _where(self):
        """(module, place name) where they are now, by the game, for keeping with what is said; (None, '') unknown."""
        spot=getattr(self.bridge,'last_place',None) or {}
        module=spot.get('module') or (self.state.get('context') or {}).get('module')
        place=' on '.join(x for x in (spot.get('areaName') or '',planet_of(spot.get('module') or module or '')) if x)
        return (module,place) if module else (None,'')

    def _memory(self):
        """The companion's record of the journey, opened on first use beside its profile."""
        with self.lock:
            if self.record is None:
                path=self.profile.path
                self.record=Record(path.with_name(path.stem+'.record.sqlite'))
                self.witness=Witness(self.record,self.profile.snapshot()['name'])
            return self.record

    def close_memory(self):
        with self.lock:
            if self.record is not None:
                self.record.close()
                self.record=self.witness=None
                self.vector_index=VectorIndex()
            if self.timeline is not None:
                self.profile.timeline=None
                self.timeline.close()
                self.timeline=None

    # Where the game stands in the journey (timeline.py): a save loaded finds them as they were when it was made

    def _timeline(self):
        with self.lock:
            if self.timeline is None:
                path=self.profile.path
                self.timeline=Timeline(path.with_name(path.stem+'.timeline.sqlite'))
                self.profile.timeline=self.timeline
            return self.timeline

    def _journey(self,now):
        """Each time the game says where it stands (its own count of seconds played, and the mark its save carries
        when the engine keeps one): if that is not where they were, they are put back to how that point of the
        journey can see them. True when it was not."""
        place=getattr(self.bridge,'last_place',None)
        played=place.get('playedSeconds') if isinstance(place,dict) else None
        if type(played) is not int or not place.get('module',True) or self.journey_turning:
            return False   # the game cannot say, or no game is in play (its menu counts no seconds: that is not a new game)
        try:
            record,timeline=self._memory(),self._timeline()
            tag=place.get('tag') if isinstance(place.get('tag'),str) and not self.mark_refused else None
            raw_tag=tag
            if self.company is not None and tag is not None:
                self.company.join(self.profile.snapshot()['name'],self)
                tag=self.company.own_mark(self.profile.snapshot()['name'],raw_tag)   # their own part of it (company.py)
            player=place.get('player') if isinstance(place.get('player'),str) else None
            whose=record.player()
            happened,branch=what_happened(played,record.last_played,tag,(record.store_id(),record.branch),record.known,
                                          record.tagged(),other_player=bool(player and whose and player!=whose))
            if happened!='on':
                # Seen in a hidden game, 2026-11-14: coming back in looks at where the game stands as well, found the
                # save's old mark still there, and turned the journey a second time. One turn at a time.
                self.journey_turning=True
                try:
                    self._journey_turn(happened,branch,played,now)
                finally:
                    self.journey_turning=False
            record.player(player)   # whose journey it is, kept the first time it is known
            record.note_played(played)
            self.profile.place(record.branch,played)
            self.profile._keep()   # as they are at this second, if that differs from what was last kept
            mark=record.store_id()+'.'+str(record.branch)
            if raw_tag is not None and tag!=mark:
                # The save the player makes next carries this, so that loading it says which branch it was made on.
                full=mark if self.company is None else self.company.compose_mark(self.profile.snapshot()['name'],mark,raw_tag)
                if getattr(self.bridge,'mark_save',lambda value:False)(full):
                    record.tagged(now=True)
                else:
                    self.mark_refused=True
            self._keep_body(played)
            return happened!='on'
        except Exception as error:
            self._set(memory='Their place in the journey could not be kept: '+str(error)[:160])
            return False

    def _journey_turn(self,happened,branch,played,now):
        """The game stands somewhere else in the journey: an earlier or another save was loaded (or it came back
        from a crash at its last save), or a new game was begun. Their record goes on from that point on a branch of
        its own, and everything else about them is as that point can see it."""
        record,timeline=self.record,self.timeline
        before=self.profile.snapshot()
        found=body=None
        if happened=='new':
            record.new_journey()
        else:
            record.fork(branch,played)
            lineage=record.lineage()
            found,body=timeline.at(lineage,played),timeline.body_at(lineage,played)
        again=False
        if (not found or not found[0].get('sheet')) and happened=='load':   # nothing kept from then, or kept as nobody yet
            # The game stands before they existed on this journey. The owner's ruling, 2026-11-14: the same person
            # comes back ("the player expects Dessa to walk in, she is now tied to the save file"): they are as
            # they were when they first existed, and meet their partner again.
            whole=record.journey_branches()
            first=timeline.first_person(whole)
            if first:
                found,again=(first[0],played),True
                body=timeline.first_body(whole,first[0].get('name'))
            else:
                # Nothing of them was ever kept on this journey (it is older than this keeping): they cannot be put
                # back, and are left as they are rather than made nobody.
                self.profile.place(record.branch,played)
                self._journey_reset()
                self._set(error='',last_action='The game stands at an earlier point; nothing of them was kept from then, so they are as they were.')
                return
        self._journey_reset()
        self.profile.place(record.branch,played)
        after=self.profile.restore(found[0] if found else None,played-found[1] if found else 0)
        self.task=after.get('task')
        if self.witness:
            self.witness.own_name=after['name']
        self._body_back(before,after,body)
        if after.get('sheet'):
            # How things stand between them now is where the telling starts from: being put back is not something
            # that happened between the two.
            self.bond_shown=self._bond_now(after)
            self._tell(after['name']+(' is with you again, as on the day you met.' if again else
                                      ' is as they were at this point of the journey.'))
            self._set(error='',last_action='The game stands at another point of the journey: they are as they were then.')
        else:
            self._set(error='',last_action='A new journey, or a point before anyone travelled with you: nobody is with you yet.')

    def _journey_reset(self):
        """What they had in hand belonged to where the game stood before: nothing of it carries over."""
        self.epoch+=1
        self.pending=None
        self._thinking_noticed=False
        self._set(busy=False)
        self._talk_over()
        self.recent_talk_labels=[]
        self._known_partner=''
        if self.witness:
            self.witness.reset()
        self.vector_index=VectorIndex()
        self.unanswered.clear()
        self.plan,self.step=[],None
        self.goal_due=self.goal_seen=self.goal_quiet_from=self.told_pending=None
        self.goal_to_say=[]
        self.refusals=[]
        self.post_turns=[]
        self.bond_shown,self.to_tell=None,[]
        self.fight_seen=self.heard_seen=self.found_seen=self.found_to_raise=self.found_pending=None
        self.partner_stood=self.ask_read=self.life_pending=None
        self.diary_pending=self.diary_last=None
        self.party_view_pending=None
        self.conviction_pending=None
        self.bench_session=None
        self.trade_session=None
        self.loyalty_pending=None
        self.interject_state=interject.new_state()
        self.letter_pending=None
        self.quest_due=self.quest_pending=self.change_pending=self.change_again=self.quest_again=None
        self.favour_due=0

    def _body_file(self,name):
        find=getattr(self.bridge,'body_file',None)
        return find(name) if find and name else None

    def _keep_body(self,played):
        """Their own character, as the game keeps it for them beside their engine, is kept whenever it has changed."""
        profile=self.profile.snapshot()
        file=self._body_file(profile['name']) if profile.get('sheet') else None
        if not file or not file.is_file():
            return
        stat=file.stat()
        seen=(profile['name'],stat.st_mtime_ns,stat.st_size)  # the clock alone can read the same for two writes close together
        if seen!=self.body_seen:
            self.body_seen=seen
            self.timeline.keep_body(self.record.branch,played,profile['name'],file.read_bytes())

    def _body_back(self,before,after,body):
        """Their character in the game is put back as well, when it is not what that point of the journey had: they
        step out, the file the game keeps for them is put back, and they come in again."""
        here=bool(after.get('sheet'))
        file=self._body_file(after['name']) if here else None
        now_bytes=file.read_bytes() if file and file.is_file() else None
        back=here and body is not None and body[0]==after['name'] and body[1]!=now_bytes
        same=here and bool(before.get('sheet')) and before['name']==after['name']
        if same and not back:
            return
        was_in=bool(self.bridge.guest) or self.out_for_journey
        if self.bridge.guest:
            self.bridge.leave()
        self.out_for_journey=was_in and not here   # nobody is with the player at this point: whoever was has stepped out
        if back:
            file.parent.mkdir(parents=True,exist_ok=True)
            fresh=file.with_name(file.name+'.back')
            fresh.write_bytes(body[1])
            fresh.replace(file)
            self.body_seen=None
            # A game still running keeps its own copy of them and would hand it back: it is asked to let go of it,
            # and then takes the character they bring.
            getattr(self.bridge,'forget_seat',lambda name:None)(after['name'])
        if was_in and here and self.state['mode']!='off':
            try:
                self._handle('connect',None)
            except Exception as error:
                self._set(error='They could not come back in: '+str(error)[:160])

    def _retire_memory(self):
        """A new person starts with no memories. The old record is set aside, never deleted."""
        self.close_memory()
        path=self.profile.path.with_name(self.profile.path.stem+'.record.sqlite')
        retire.rename_archived(path,'retired')

    def _archive_timeline(self):
        """Set aside the retired companion's timeline db on disk without deleting it."""
        self.close_memory()
        tpath=self.profile.path.with_name(self.profile.path.stem+'.timeline.sqlite')
        retire.rename_archived(tpath,'archived')

    def _sync_host_journey_mark(self,departed_name='',*,only_if_marked=False):
        """Anchor the active record/timeline at the running host's current clock and update `companiontag`."""
        if not self.bridge.host or not hasattr(self.bridge,'where_in_journey'):
            return
        cur_place=self.bridge.where_in_journey()
        if not isinstance(cur_place,dict) or type(cur_place.get('playedSeconds')) is not int:
            return
        raw_tag=cur_place.get('tag') if isinstance(cur_place.get('tag'),str) else ''
        if only_if_marked and not raw_tag:
            return
        played_now=cur_place['playedSeconds']
        rec,tl=self._memory(),self._timeline()
        rec.player(cur_place.get('player') if isinstance(cur_place.get('player'),str) else None)
        rec.note_played(played_now)
        self.profile.place(rec.branch,played_now)
        self.profile._keep()
        if self.company is not None and departed_name:
            raw_tag=self.company.drop_mark(departed_name,raw_tag)
        snap=self.profile.snapshot()
        mark=rec.store_id()+'.'+str(rec.branch)
        if self.company is not None:
            full=self.company.compose_mark(snap['name'],mark,raw_tag) if snap.get('sheet') else (raw_tag or mark)
        else:
            full=mark
        if getattr(self.bridge,'mark_save',lambda v:False)(full):
            rec.tagged(now=True)

    def _memory_line(self):
        count=self.record.count() if self.record is not None else 0
        if not count:
            return 'Nothing remembered yet.'
        hours=(self.record.last_played or 0)/3600.0
        line=f'Remembers {count} things'+(f' over {hours:.1f} hours of play.' if hours>=0.1 else '.')
        return line+(f' The last reply drew on {self.last_recalled} of them.' if self.last_recalled else '')

    def _witness(self,context):
        """Write what just happened into the record. A memory fault never stops the companion."""
        host=getattr(self.bridge,'last_host_state',None)
        # A scene of the game's own takes their body away for as long as it plays, and they are still there for it:
        # what is said in it is heard, so long as their game is in the same place as their partner's. Seen in hidden
        # games, 2026-11-19: Trask's last words went unheard by every companion; with the scene and his lesson playing
        # one after another, their body was away nearly the whole time, and by the time it came back the game's log
        # of the last twelve lines had moved past what he said. A scene longer than twelve lines loses the same way.
        here=context.get('connected') or (bool(context.get('module')) and context.get('module')==(host or {}).get('module'))
        if not host or not here:
            return
        try:
            self._memory()
            own=(context.get('own') or {}).get('id')
            # What is said between the player and the companion itself is kept as their own conversation.
            self.witness.muted=bool(self.talk)
            if self.witness.see(host,getattr(self.bridge,'last_place',None),own_id=own):
                self._set(memory=self._memory_line())
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _spot_bodies(self,context):
        """Notice any body newly lying near them on each look before the game clears it away, keeping the name a
        creature had while alive when death renames it 'Remains'."""
        if not context.get('connected'):
            return
        module=context.get('module')
        if module is not None and module!=getattr(self,'body_module',module):
            self.fresh_bodies=[]
        if module is not None:
            self.body_module=module
        live=getattr(self,'live_names',None)
        if live is None:
            self.live_names=live={}
        if len(live)>400:
            live.clear()
        for x in context.get('nearby') or []:
            if x.get('type','creature')=='creature' and not x.get('dead') and x.get('name') and x.get('name')!='Remains':
                live[x.get('id')]=x['name']
        fresh=getattr(self,'fresh_bodies',None)
        if fresh is None:
            self.fresh_bodies=fresh=[]
        dead_creatures=[x for x in (context.get('nearby') or []) if x.get('dead') and x.get('type','creature')=='creature']
        for body in (x for x in context.get('nearby') or [] if (x.get('dead') and x.get('type','creature')=='creature')
                     or (x.get('type')=='placeable' and x.get('tag')==BODY_TAG)):
            if body.get('id') not in self.bodies_seen:
                self.bodies_seen.add(body.get('id'))
                if body.get('type')=='placeable' and body.get('tag')==BODY_TAG and dead_creatures:
                    continue
                real=live.get(body.get('id')) if body.get('name') in (None,'','Remains') else None
                fresh.append(body_line(dict(body,name=real) if real else body))

    def _since_they_spoke(self,record,context):
        """What has happened around them since they last answered their partner, newest last: what was said near
        them, a fight, someone falling, a place reached; and any body newly lying near them. It goes with the
        player's line (persona.since_note), so that it is on their mind when they answer."""
        newest=record.select(kinds=SINCE_KINDS,limit=SINCE_LOOK)
        mg_notes=[e for e in record.select(kinds=('noted',),limit=6) if (e.get('source') or {}).get('minigame')]
        mark=self.spoke_mark
        self.spoke_mark=max([e['id'] for e in newest+mg_notes]+[mark or 0])
        fresh=[e for e in reversed(newest) if mark is not None and e['id']>mark]
        lines=[e['text'] for e in fresh]+[e['text'] for e in reversed(mg_notes) if mark is not None and e['id']>mark]
        self._spot_bodies(dict(context,connected=True))
        bodies=list(getattr(self,'fresh_bodies',()) or ())
        if hasattr(self,'fresh_bodies'):
            self.fresh_bodies=[]
        lines.extend(bodies)
        # A place reached stays in the note however much was said there after (seen 2026-11-19 on gpt-oss-120b: four
        # lines of a stranger's talk pushed "Arrived at Tatooine - Dune Sea" out, and asked what was around them they
        # described the place before, word for word). It comes first, as it came first.
        arrived=[e['text'] for e in fresh if e['kind']=='arrival'][-1:]
        if arrived and len(lines)>SINCE_MOST:
            rest=[x for x in lines if x!=arrived[0]]
            lines=arrived+rest[-(SINCE_MOST-1):]
        return lines

    def _think(self,client,profile,message,context,talk=None):
        """Off the game loop: gather what bears on the message from memory, then ask for the reply."""
        memory=None
        # Which rules bear on the line, by meaning (focus.py): only those, and the ones the game's facts call for. A
        # stage direction ("[A fight has just ended.]") is routed by its own words too: unrouted, it carried every rule
        # (seen 2026-11-23 in the prompt trace: 6 of 10 replies, their rules about 11,500 characters each).
        meaning=focus.by_meaning(message.strip('[] '),getattr(client,'embed',None))
        if meaning is not None:
            context=dict(context,_focus=sorted(meaning))
            self.last_focus=sorted(meaning)
        self.life_recalled=None
        if self.state.get('gear'):
            context=dict(context,own_gear=self.state['gear'])  # what they have on and carry, beside what they can do
        try:
            record=self._memory()
            if not message.startswith('['):
                since=self._since_they_spoke(record,context)
                if since:
                    context=dict(context,_since=since)
            if (profile.get('force_bond') or {}).get('status')=='active' and int((profile.get('force_bond') or {}).get('tier') or 0)>=3:
                fell_rows=record.select(kinds=('fell',),limit=2)
                if fell_rows:
                    context=dict(context,_bond_losses=[e['text'] for e in fell_rows])
            mode=profile.get('long_memory','full')
            now=record.last_played or 0
            held=None
            if talk and talk.get('pick'):
                # A line chosen from the options needs no reading: what it attempts is already known, and the
                # game has ruled on it. It is searched for by its own meaning and its rare words.
                reading,plan=None,dict(queries=[message],terms=telling_words(record,[message]),unknown=[])
            else:
                held=self._held_beside(client,profile,message,record,now)
                early=self._answer_early(client,profile,message,context,talk,record,now)
                reading,plan,answer=self._read_and_answer(client,profile,message,context,talk,record,now)
                if self._missed_claim(reading,held):
                    # Read as no claim, yet it goes against what they know: it is one, answered the careful way.
                    reading,answer,early=dict(reading,claim=True),None,None
                    plan=plan_from_reading(record,reading,message,now)
                if reading and reading.get('_slim') and answer is None:
                    if reading.get('claim') and reading.get('clear')!='vague':
                        # Claim gate hit: skip slow read_line(), run keyword/semantic search + hold_against in decide().
                        plan=plan_from_words(record,message,now)
                        plan['skip']=False
                    elif reading.get('needs_memory') or reading.get('clear')=='vague':
                        # Memory or vague gate hit: escalate to full read_line() for stranger/place/search precision.
                        full_reading,full_plan=self._read(client,profile,message,record,now)
                        if full_reading is not None:
                            reading,plan=full_reading,full_plan
                        else:
                            plan=plan_from_words(record,message,now)
                            plan['skip']=False
                if reading:
                    self.attempt_read=(message,reading.get('attempt'),reading.get('claim') is True)
                    self.ask_read=(message,reading.get('attempt'),reading.get('ask') or 'none')
                if answer is not None and plan.get('skip') and reading['clear']!='vague' and not plan.get('strangers'):
                    # One call read the line and answered it: it was clear and nothing remembered bears on it.
                    self.asked_meaning=False
                    self.last_recalled=0
                    self.memory_executor.submit(self._log_reading,message,reading,plan,[],mode+', read and answered in one call',now)
                    return answer
                if early is not None and reading and plan.get('skip') and reading['clear']!='vague' and not plan.get('strangers'):
                    # The line was understood and nothing remembered bears on it: the answer begun while it was
                    # being read stands. The wait was the longer of the two calls, not their sum.
                    try:
                        answer=early.result(timeout=90)
                        self.asked_meaning=False
                        self.last_recalled=0
                        self.memory_executor.submit(self._log_reading,message,reading,plan,[],mode+', answered while reading',now)
                        return answer
                    except Exception:
                        pass  # the early answer failed: answer the careful way below
            if record.count() or reading or talk:
                try:
                    memory=remember_for(record,message,now,mode=mode,embed=client.embed if mode=='full' else None,
                                        model=EMBED_MODEL,index=self.vector_index,plan=plan)
                except (Player2Error,AttributeError):
                    # Meaning search needs Player2; words alone still work without it.
                    memory=remember_for(record,message,now,mode='keyword' if mode=='full' else mode,plan=plan)
            if reading:
                memory['reading']=reading
                settled=self._held_settled(reading,held,memory.get('recalled'))
                if settled:
                    memory['held']=settled   # already decided with all it needed: the reply does not ask again
                # Unclear: they ask, once. A second unclear line in a row is taken as it was read.
                memory['ask_first']=reading['clear']=='vague' and not self.asked_meaning
                self.asked_meaning=reading['clear']=='vague'
                self.memory_executor.submit(self._log_reading,message,reading,plan,memory['ids'],mode,now)
        except Exception as error:
            self._set(memory='Memory was unavailable for this reply: '+str(error)[:160])
            memory=None
        if memory is None:
            return client.decide(profile,message,context,talk=True) if talk else client.decide(profile,message,context)
        self._add_known(memory,record,context,(memory.get('reading') or {}).get('people') or [],now)
        self.last_recalled=len(memory['recalled'])
        try:
            # The chapters of their own life that came back to them for this line (for the journal, afterwards).
            came=[(entry.get('source') or {}).get('chapter') for entry in record.select(kinds=('life',),ids=memory['ids'])] if memory.get('ids') else []
            self.life_recalled=(message,[key for key in came if key])
        except Exception:
            self.life_recalled=None
        if talk:
            if talk.get('note'):
                memory['talk']=talk['note']
            return client.decide(profile,message,context,memory=memory,talk=True)
        return client.decide(profile,message,context,memory=memory)

    @staticmethod
    def _needs_held_beside(message):
        """Run speculative hold_against beside reading only for narrator-note/bracket spoofs or passed-exchange cues."""
        return bool(isinstance(message, str) and message and not message.startswith('[') and _HELD_BESIDE_RE.search(message))

    def _held_beside(self,client,profile,message,record=None,now=0):
        """The short verdict on a typed line (persona.held_messages), begun at the same time as its reading, with what
        just happened (read from the record, as the reply is shown it) and nothing searched from memory yet: a future,
        or None."""
        if not self._needs_held_beside(message) or not hasattr(client,'hold_against'):
            return None
        try:
            happened=remember_for(record,message,now,mode='off')['recent'] if record is not None else []
        except Exception:
            happened=[]
        try:
            return self.held_executor.submit(client.hold_against,profile,message,dict(recent=happened,recalled=[]),
                                             partner=(self.state['context'].get('leader') or {}).get('name') or '')
        except RuntimeError:
            return None   # shutting down

    def _held_settled(self,reading,held,recalled=None):
        """The verdict begun beside the reading, when the line is a claim and that verdict had all it needed: the
        game's record settled it (a thing or credits between the two of them), or nothing was recalled for the line
        either, so it was asked with the very same things. It then stands and is not asked for again. Otherwise None."""
        if held is None or not reading or not reading.get('claim') or reading.get('in_play'):
            return None
        if not held.done() and recalled:
            return None   # memory may change it: the reply asks with what was recalled
        try:
            verdict=held.result(timeout=0 if held.done() else HELD_WAIT)
        except Exception:
            return None
        if not verdict:
            return None
        return verdict if (len(verdict)>2 and verdict[2]) or not recalled else None

    def _missed_claim(self,reading,held):
        """Whether the reading took the line for no claim while the verdict begun beside it found it goes against
        what they know. A verdict not back in time, or that failed, changes nothing."""
        if held is None or not reading or reading.get('claim') or reading.get('in_play') or reading.get('attempt')=='offer':
            return False
        try:
            verdict=held.result(timeout=HELD_WAIT)
        except Exception:
            return False
        return bool(verdict) and verdict[0]=='goes_against'

    def _answer_early(self,client,profile,message,context,talk,record,now):
        """Begin the answer at once, with what just happened and nothing recalled, while the line is being read.
        It is used only if the reading then says no memory was needed and the line was clear; otherwise it is
        thrown away and the answer is made the careful way. Returns the pending answer, or None when this
        does not apply: the player set replies to careful, the line is not theirs, something has just
        happened in the conversation that the answer must be told of, or this client cannot read."""
        if (profile.get('answers',ANSWERS_DEFAULT)!='quick' or profile.get('reads_you','reader')!='reader' or message.startswith('[')
                or (talk and talk.get('note')) or not hasattr(client,'read_line')):
            return None
        try:
            first=remember_for(record,message,now,mode='off')
            self._add_known(first,record,context,[],now)
            other=self.client_factory(profile['game_client_id'])
            if talk:
                return self.early_executor.submit(other.decide,profile,message,context,memory=first,talk=True)
            return self.early_executor.submit(other.decide,profile,message,context,memory=first)
        except Exception:
            return None

    def _read_and_answer(self,client,profile,message,context,talk,record,now):
        """The reading of the player's line, the search plan made from it, and, when Replies is set to one call
        and the line was clear with nothing remembered bearing on it, the answer given in that same call.
        Returns (reading, plan, answer or None). Without that setting, for a line that is not the player's own,
        when something has just happened in the conversation, or if the one call fails, the line is read the
        usual way and answer is None."""
        if (profile.get('answers',ANSWERS_DEFAULT)!='together' or profile.get('reads_you','reader')!='reader' or message.startswith('[')
                or (talk and talk.get('note')) or not hasattr(client,'read_and_answer')):
            return (*self._read(client,profile,message,record,now),None)
        spot=getattr(self.bridge,'last_place',None) or {}
        place=' on '.join(x for x in (spot.get('areaName') or '',planet_of(spot.get('module') or '')) if x)
        began=time.monotonic()
        try:
            first=dict(remember_for(record,message,now,mode='off',recent_events=4),unsearched=True)
            self._add_known(first,record,context,[],now)
            reading,answer=client.read_and_answer(profile,message,context,memory=first,talk=bool(talk),place=place,
                                                  hours=now/3600.0,places=record.planets_visited())
            plan=plan_from_reading(record,reading,message,now)
        except Exception:
            # The one call could not be made or read: the line is read by itself, as before.
            return (*self._read(client,profile,message,record,now),None)
        self.last_read_seconds=round(time.monotonic()-began,2)
        self._set(reading='Read as: '+reading['reading']+(' They could not tell what you meant.' if reading['clear']=='vague' else ''))
        return reading,plan,answer

    def _read(self,client,profile,message,record,now):
        """The reader: Player2 says what the player is doing with the line, and that reading plans the memory
        search. Returns (reading, plan), or (None, None) when the word rules are to be used: the switch is on
        "words", the line is not the player's own, or the reading failed."""
        if profile.get('reads_you','reader')!='reader' or message.startswith('['):
            return None,None
        turns=[(profile['name'] if m.get('role')=='assistant' else 'Partner',m.get('content','')[:300])
               for m in profile['history'][-6:] if not m.get('content','').startswith('[')][-4:]
        spot=getattr(self.bridge,'last_place',None) or {}
        place=' on '.join(x for x in (spot.get('areaName') or '',planet_of(spot.get('module') or '')) if x)
        began=time.monotonic()
        try:
            reading=client.read_line(profile['name'],message,recent=turns,place=place,hours=now/3600.0,
                                     places=record.planets_visited())
            plan=plan_from_reading(record,reading,message,now)
            self.last_read_seconds=round(time.monotonic()-began,2)
        except Player2Error as error:
            self.last_read_seconds=round(time.monotonic()-began,2)
            self.asked_meaning=False
            self._set(reading='Player2 could not read the line first ('+str(error)[:90]+'), so the word rules were used.')
            self.memory_executor.submit(self._log_reading,message,None,None,[],'failed: '+str(error)[:120],now)
            return None,None
        except AttributeError:
            return None,None  # a client that cannot read: the word rules are used
        self._set(reading='Read as: '+reading['reading']+(' They could not tell what you meant.' if reading['clear']=='vague' else ''))
        return reading,plan

    def _log_reading(self,message,reading,plan,reader_ids,mode,now):
        """One line per thing the player said, in a private file beside the profile: the reader's reading and
        what each planner would search for. This is the test set that comes from real play. It holds the
        player's own words, so it stays on this PC and is never committed."""
        try:
            record=self._memory()
            words=plan_from_words(record,message,now)
            by_words=[e['id'] for e in search(record,words,now)['entries']]  # exact words only: no extra Player2 call
            keep=lambda p: None if p is None else {k:p.get(k) for k in ('planet','played_from','played_to','timed','unknown',
                                                                        'abstain','skip','terms','queries')}
            entry=dict(at=time.strftime('%Y-%m-%dT%H:%M:%S'),played=now,line=message,memory_mode=mode,reading=reading,
                       read_seconds=getattr(self,'last_read_seconds',None),
                       reader_plan=keep(plan),reader_recalled=list(reader_ids),words_plan=keep(words),words_recalled=by_words)
            path=self.profile.path.with_name(self.profile.path.stem+'.reader-log.jsonl')
            with path.open('a',encoding='utf-8') as handle:
                handle.write(json.dumps(entry,ensure_ascii=False)+'\n')
        except Exception:
            pass  # the log is for study; it never stops a reply

    def _add_known(self,memory,record,context,named,now):
        try:
            memory['known']=self._known(record,context,named,now)
        except Exception:
            pass  # who they know is help, never a reason not to answer

    def _known(self,record,context,named,now):
        """Who-you-know (compiler.py stage 3; SPEC-912 5.1: eligible, informed and believed are different things): for
        each person around them who is not travelling with them, each person the line names, and any travelling party
        member of whom their record holds witnessed words or an earned view, what their record holds of them, newest
        first, each with how they know it; or that it holds nothing. [(name, [lines])], at most KNOWN_PEOPLE people."""
        self_and_leader={(context.get('leader') or {}).get('name'),(context.get('own') or {}).get('name')}
        with_you=[p for p in (context.get('party_with_you') or []) if p and p not in self_and_leader]
        with_you_set=set(with_you)
        named_set={' '.join(str(n or '').split()) for n in (named or [])}
        around=[x.get('name') for x in context.get('nearby') or []
                if x.get('type','creature')=='creature' and not x.get('dead') and x.get('name')]
        people=[]
        for name in list(named)+[a for a in around if a not in with_you_set]+with_you:
            name=' '.join(str(name or '').split())
            if name and name not in self_and_leader and name not in people and name==name.strip() and name!=name.lower():
                people.append(name)
        known,used=[],0
        for name in people:
            if len(known)>=KNOWN_PEOPLE:
                break
            if name in with_you_set:
                entries=party_views.about_member(record,name,limit=KNOWN_LINES)
                if not entries and name not in named_set:
                    continue
                if not entries:
                    entries=[e for e in record.about(name,limit=1) if e.get('kind')=='party']
            else:
                entries=record.about(name,limit=KNOWN_LINES)
            lines=[]
            for entry in entries:
                line=label(entry,now)
                line=line if len(line)<=KNOWN_LINE_CHARS else line[:KNOWN_LINE_CHARS-1].rstrip()+'…'
                if used+len(line)>KNOWN_CHARS:
                    break
                used+=len(line)
                lines.append(line)
            known.append((name,lines))
        return known

    def _evidenced(self,call,profile,situation,*args,**kwargs):
        """A life call with what in their record bears on its own situation (compiler.py, stage 2b; SPEC-912 9.1: the
        query is the whole situation, not the last few lines). Recalled here, on the worker thread, by words and, with
        their memory set to full, by meaning; a fault or nothing found leaves the call as it was."""
        try:
            lines=self._evidence(profile,situation,getattr(getattr(call,'__self__',None),'embed',None))
        except Exception:
            lines=[]
        return call(dict(profile,_evidence=lines) if lines else profile,*args,**kwargs)

    def _evidence(self,profile,situation,embed=None):
        """Up to EVIDENCE_LINES lines of their record that bear on the situation, each with how they know it, leaving
        out what the call is already shown."""
        mode=profile.get('long_memory','full')
        said=[situation] if isinstance(situation,str) else [str(x) for x in situation or []]
        query=' '.join(' '.join(said).split())[:1200]
        if mode=='off' or not query:
            return []
        record=self._memory()
        now=int(profile.get('played') or 0)
        try:
            got=remember_for(record,query,now,mode=mode,embed=embed if mode=='full' else None,model=EMBED_MODEL,
                             index=self.vector_index,limit=EVIDENCE_LINES,budget=EVIDENCE_CHARS)
        except (Player2Error,AttributeError):
            # Meaning search needs Player2; words alone still work without it.
            got=remember_for(record,query,now,mode='keyword' if mode=='full' else mode,limit=EVIDENCE_LINES,
                             budget=EVIDENCE_CHARS)
        shown=[' '.join(x.split()) for x in said if len(x.strip())>15]
        return [line for line in got['recalled'] if not any(s in ' '.join(line.split()) for s in shown)]

    def _remember_turn(self,message,decision):
        """What was said goes into the record word for word, with what the companion noted."""
        try:
            record=self._memory()
            module=self.state['context'].get('module') or ''
            area=(getattr(self.bridge,'last_place',None) or {}).get('areaName') or ''
            if not message.startswith('['):
                record.append('said_player','"'+message[:900]+'"',how='told',module=module,area=area)
            record.append('said_self','"'+decision['reply']+'"',how='said',module=module,area=area)
            for fact in decision['remember']:
                record.append('noted',fact,how='concluded',module=module,area=area)
            self._set(memory=self._memory_line())
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _index(self,now):
        """Keep the search-by-meaning index up with the record, a batch at a time, in the background."""
        if self.index_pending and self.index_pending.done():
            future,self.index_pending=self.index_pending,None
            try:
                future.result()
            except Exception as error:
                self._set(memory='Memory search by meaning is unavailable: '+str(error)[:120])
        if (self.index_pending or self.record is None or self.state['mode']!='player2' or now-self.last_index<20):
            return
        profile=self.profile.snapshot()
        if profile.get('long_memory','full')!='full' or not profile['game_client_id']:
            return
        self.last_index=now
        client=self.client_factory(profile['game_client_id'])
        self.index_pending=self.memory_executor.submit(self._index_batch,client,self.record)

    @staticmethod
    def _index_batch(client,record):
        waiting=record.without_vectors(EMBED_MODEL,64)
        if not waiting:
            return 0
        vectors=client.embed([w['text'] for w in waiting])
        record.store_vectors(EMBED_MODEL,len(vectors[0]),{w['id']:unit(v).tobytes() for w,v in zip(waiting,vectors)})
        return len(waiting)

    # The seat: a friend's, or the companion's

    def _step_away(self):
        """Player2 off. The seat is a person's, so the companion leaves the game and nothing of theirs
        stays behind to act. Their character, their sheet and their record are kept."""
        name=self.profile.snapshot()['name']
        module=self.state['context'].get('module') or ''
        left=bool(self.bridge.guest) and self.bridge.leave()
        if left:
            self.away=True
            try:
                self._memory().append('noted',name+' stepped away from the journey.',how='saw',module=module)
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
        self.returning=False
        self._plan_drop()
        if self.task:
            self._task_end('Player2 was turned off')
        self.previous_chat=None
        self.gear_tick_seen=None
        self.talk=None
        self.talk_marked=False
        self.talk_client_id=None
        self.recent_talk_labels=[]
        pack_ui.reset(self,unmark_host=True)
        self._set(mode='off',connected=False,context={},gear=None,host_items=None,level_options=None,error='',
                  last_action=(name+' has left the game. ' if left else '')+'Player2 is off: the seat is free for a friend. '+
                  ('This game was started for your companion, so it listens on this PC only: for a friend to join, '
                   'close it and start it again with Player2 off. ' if getattr(self.bridge,'host_local',False) and self.bridge.host else '')+
                  ('Their character and their memory are kept for when you turn Player2 back on.' if left else ''))

    def _seat_must_be_free(self):
        """The owner's ruling (2026-11-12): while a friend holds the seat, the companion is not brought in beside
        them. Turning Player2 on, or connecting, is refused and says why."""
        held=getattr(self.bridge,'seat_held_by_other',None)
        who=held() if held and self.bridge.host and not self.bridge.guest else ''
        if who:
            raise ValueError(who+' holds the party seat, so your companion stays out of the game. Bring your '
                             'companion in once they have left.')

    def _come_back(self):
        """Player2 on again after they stepped away: the same character rejoins."""
        self.away=False
        action=self.bridge.join()
        if self.bridge.guest:
            self.returning=True
            self.previous_chat=self.bridge.guest.cmd('coopchat 30').get('output',[])
            action=self.profile.snapshot()['name']+' is back in the game with the character they left with.'
        self._set(error='',last_action=action)

    def _note_return(self,context):
        """Once they stand in the world again, the record says they were away, so they never claim
        to have seen what happened in between."""
        if not self.returning or not context.get('connected'):
            return
        self.returning=False
        try:
            self._memory().append('noted',self.profile.snapshot()['name']+' rejoined the journey. They were not there for '
                                  'whatever happened while they were away.',how='saw',module=context.get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    # Their stand between light and dark: stated by them, moved only by what they live through

    def _maybe_stand(self,now):
        """A character written before stands were kept is asked once where they stand."""
        profile=self.profile.snapshot()
        if (profile.get('alignment') is not None or not profile.get('sheet') or self.state['mode']!='player2'
                or not profile['game_client_id'] or self.pending or self.unanswered or now-self.last_stand_try<120):
            return
        self.last_stand_try=now
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'state_alignment'):
            return
        self.pending=(self.executor.submit(client.state_alignment,profile),self.epoch,('stand',))
        self.last_think=now
        self._set(busy=True,error='')

    def _maybe_nature(self,now):
        """Each character is asked once, as themselves, what their temperament is."""
        profile=self.profile.snapshot()
        if (isinstance(profile.get('nature'),dict) or not profile.get('sheet') or self.state['mode']!='player2'
                or not profile['game_client_id'] or self.pending or self.unanswered or now-self.last_nature_try<120):
            return
        self.last_nature_try=now
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'state_nature'):
            return
        self.pending=(self.executor.submit(client.state_nature,profile),self.epoch,('nature',))
        self.last_think=now
        self._set(busy=True,error='')

    def _maybe_appraise(self,context,now):
        """The game's own measure of the player has just moved: they did something it counts as light or dark.
        The companion, having seen it, forms its own view. Talk alone never comes here: only a deed the
        game itself has judged."""
        stands=(context.get('partner_alignment') or {}).get('value')
        if type(stands) is not int:
            return
        if self.partner_stood is None or not context.get('connected'):
            self.partner_stood=stands  # where they stood when the companion first saw them, or while it was away
            return
        if stands==self.partner_stood or self.pending or self.unanswered:
            return
        shift,self.partner_stood=stands-self.partner_stood,stands
        if time.monotonic()<self.own_shift_until:
            self.own_shift_until=float('-inf')
            return  # it moved because of what they said to the companion, who has already answered that
        self._goal_event('deed',context,now,toward='light' if shift>0 else 'dark')   # by the game's own count
        profile=self.profile.snapshot()
        partner=self._partner_name()
        happened=[]
        try:
            happened=[e['text'] for e in reversed(self._memory().select(kinds=('conversation','fight','fell'),limit=8))]
            self._memory().append('noted','What '+partner+' had just done counted toward the '+('dark' if shift<0 else 'light')+
                                  ' side.',how='saw',module=context.get('module') or '',people=[partner])
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        if self.state['mode']!='player2' or not profile['game_client_id'] or not profile.get('sheet') or not profile.get('alignment'):
            return
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'appraise'):
            return
        self.pending=(self.executor.submit(self._evidenced,client.appraise,profile,happened,happened,partner,shift),self.epoch,
                      ('appraise',dict(shift=shift,partner=partner,happened=happened[-2:],module=context.get('module') or '',
                                       asked=happened)))
        self.last_think=now
        self._set(busy=True,error='',last_action='They are taking in what '+partner+' just did.')

    # What they have set their heart on (goal.py): born from what happens in play, chosen and counted by code

    def _goal_facts(self,context,profile,full=False):
        """What the game shows now that a want can be counted by, or filled in from. full: with the worlds their
        record has (asked of the record, so only when a want may be born)."""
        name=profile['name']
        level=self.witness.levels.get(name) if self.witness else None
        if type(level) is not int:
            level=(context.get('own_sheet') or {}).get('level')
        others=others_with_them(context)
        stand=(profile.get('alignment') or {}).get('value')
        been=[]
        if full:
            try:
                been=self._memory().planets_visited()
            except Exception:
                been=[]  # a memory fault does not stop them
        return dict(planet=planet_of(context.get('module')),been=been,
                    homeworld=((profile.get('sheet') or {}).get('identity') or {}).get('homeworld') or '',
                    others=len(others) if others is not None else None,level=level if type(level) is int else None,
                    stand=stand if type(stand) is int else None,played=float(profile.get('played') or 0),
                    partner=(context.get('leader') or {}).get('name') or '',own=name)

    def _goal_event(self,event,context,now,**more):
        """Something has happened, by the game. The wants that are open may be counted by it; with room for one
        (two may be open at once, a short one and a long one), one may be born of it. event: 'look' (how things
        stand, each time they look), 'arrival', 'level', 'joined', 'fight', 'fell' (a fight one of the two went down
        in), 'deed' (the game counted something the player did), 'skill' (a skill of theirs worked), 'made' (they
        were made to do something), 'errands', 'refused' (they did not give way), 'time' (a long quiet stretch)."""
        profile=self.profile.snapshot()
        if not profile.get('sheet'):
            return
        counted='fight' if event in ('fight','fell') else event if event in ('deed','skill','refused') else 'look'
        facts=None
        for slot in GOAL_SLOTS:
            goal=profile.get(slot)
            if not goal or goal['done']:
                continue
            facts=facts or dict(self._goal_facts(context,profile),**more)
            moved=self.profile.goal_update(goals.advance(goal,counted,facts),slot)
            if moved and goals.met(moved[1]):
                self._goal_done(context,slot)
            elif moved and moved[1]['known'] and goals.worth_telling(*moved):
                self._tell(goals.progress_notice(profile['name'],moved[1]))   # only of a want the player has been told of
        self._quest_event(counted,context,now,more)
        if event!='look':
            self._thread_event(event,context,now,more)
        if event=='look' or self.goal_due or self.state['mode']!='player2' or not profile.get('introduced'):
            return
        profile=self.profile.snapshot()
        held=[profile.get(slot) for slot in GOAL_SLOTS if profile.get(slot)]
        wanted=[g for g in held if not g['done']]
        played=float(profile.get('played') or 0)
        if (len(wanted)>=len(GOAL_SLOTS) or any(played-g['ended']<GOAL_REST_MINUTES*60 for g in held if g['done'])
                or any(played-g['played']<GOAL_APART_MINUTES*60 for g in wanted)):
            return  # no room for another, or one is just behind them, or one has only just come to them
        facts=dict(self._goal_facts(context,profile,full=True),**more)
        chosen=goals.arise(self.goal_rng,event,facts,recent=profile.get('goal_log') or [],
                           had=[g['kind'] for g in (profile.get('goal_past') or [])+held],
                           open_now=[goals.horizon(g) for g in wanted])
        if chosen:
            self.goal_due=dict(chosen=chosen,born=goals.born_words(event,facts),facts=facts,until=now+GOAL_DUE_SECONDS)

    def _maybe_goal(self,context,now):
        """Something gave rise to a want (code has chosen it). As soon as they are free they are asked once, as
        themselves, why it matters to them; unanswered within a little while, it passes."""
        due=self.goal_due
        if not due:
            return
        profile=self.profile.snapshot()
        wanted=[profile[slot] for slot in GOAL_SLOTS if profile.get(slot) and not profile[slot]['done']]
        if (now>due['until'] or not profile.get('sheet') or len(wanted)>=len(GOAL_SLOTS)
                or goals.horizon(due['chosen']) in [goals.horizon(g) for g in wanted]):
            self.goal_due=None
            return
        if (self.state['mode']!='player2' or not context.get('connected') or not profile['game_client_id'] or self.pending
                or self.unanswered or self.talk):
            return
        self.goal_due=None
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'state_goal'):
            return
        self.pending=(self.executor.submit(client.state_goal,profile,due['chosen'],due['born']),self.epoch,
                      ('goal',due['chosen'],due['born'],due['facts']))
        self.last_think=now
        self._set(busy=True,error='')

    # The hidden answer of their life (thread.py): written once, kept from everyone, found out in pieces

    def _maybe_thread(self,context,now):
        """Once they have introduced themselves, what really happened in the matter they most want to know is
        written, once, by an author's hand. They are not shown it."""
        profile=self.profile.snapshot()
        if (profile.get('thread') or not profile.get('sheet') or not profile.get('introduced') or self.state['mode']!='player2'
                or not context.get('connected') or not profile['game_client_id'] or self.pending or self.unanswered or self.talk
                or now-self.last_thread_try<120):
            return
        self.last_thread_try=now
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'write_thread'):
            return
        self.pending=(self.executor.submit(client.write_thread,profile),self.epoch,('thread',))
        self.last_think=now
        self._set(busy=True,error='')

    def _thread_event(self,event,context,now,facts):
        """Something has happened, by the game, of a kind at which a piece of it can come to them. While they follow
        a quest of their own after the rest of it (quest.py), pieces come only from its leads."""
        profile=self.profile.snapshot()
        if (self.state['mode']!='player2' or not profile.get('sheet') or quests.is_open(profile.get('quest'))
                or not threads.may_release(self.thread_rng,profile.get('thread'),event,float(profile.get('played') or 0))):
            return
        seen=dict(self._goal_facts(context,profile),**(facts or {}))
        thread=self._thread_release(threads.how_words(event,seen),context,now,seen.get('partner') or '',
                                    ARRIVAL_SETTLE if event=='arrival' else 0)
        if thread and not threads.done(thread) and self.quest_rng.random()<quests.CHANCE:   # a cold trail may be taken up again
            self._quest_offer(context,now)

    def _thread_release(self,how,context,now,partner,settle=0):
        """The next piece is theirs from now on: it goes into their record, the player is told that they learned
        something (never what), and they are given the opening to speak of it. The last piece settles it. Returns
        the thread as it now stands, or None."""
        profile=self.profile.snapshot()
        thread=self.profile.thread_found(how)
        if not thread:
            return None
        name=profile['name']
        try:
            self._memory().append('noted',threads.learned_record(name,thread),how='concluded',module=context.get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        settled=threads.done(thread)
        self._tell(threads.settled_notice(name,thread) if settled else threads.learned_notice(name,thread))
        if settled:
            self.profile.move_bond('trust',THREAD_TRUST,threads.settled_cause(thread))
        self.goal_to_say.append(dict(occasion=threads.learned_occasion(thread,partner),kind='thread',partner=partner,
                                     after=max(now+settle,(getattr(self,'last_spoken',0) or 0)+60.0)))
        self._set(last_action='They have learned something about their own past.')
        return thread

    # Their own quest (quest.py): the rest of the hidden answer, gone after on purpose, by leads the game can prove

    def _quest_offer(self,context,now):
        """A piece has come and there is more to it: they have decided to go after the rest. The leads the game can
        give are gathered now, from their record and where they stand."""
        try:
            record=self._memory()
            arrivals=record.select(kinds=('arrival',),limit=60)
            been=record.planets_visited()
            beaten={}
            for entry in record.select(kinds=('fight',),limit=30):
                for name,count in ((entry['source'] if isinstance(entry['source'],dict) else {}).get('beaten') or {}).items():
                    if type(count) is int:
                        beaten[name]=beaten.get(name,0)+count
        except Exception:
            return  # a memory fault does not stop them; the next piece may bring the thought again
        module=context.get('module') or ''
        offered=quests.offers(arrivals,planet_of(module),module,been,beaten,self.quest_rng)
        if offered:
            self.quest_due=(offered,now+QUEST_DUE_SECONDS)

    def _maybe_quest(self,context,now):
        """The leads they chose, and what following it to the end changed in them, as each comes back; and the
        choosing itself, asked once they are free."""
        profile=self.profile.snapshot()
        if self.quest_pending and self.quest_pending[0].done():
            future,whose,epoch=self.quest_pending[:3]
            due=self.quest_pending[3] if len(self.quest_pending)>3 else None
            self.quest_pending=None
            try:
                got=future.result()
                thread=profile.get('thread')
                if epoch!=self.epoch or profile['name']!=whose or not thread or threads.done(thread):
                    raise ValueError('it no longer stands as it did')
                quest=self.profile.set_quest(dict(got,about=thread['about']))
                if not quest:
                    raise ValueError('they have one already')
                partner=self._partner_name()
                self._loyal_note(quests.begun_record(whose,quest),context)
                self._tell(quests.begun_notice(whose,quest))
                self.goal_to_say.append(dict(occasion=quests.begun_occasion(quest,partner),kind='quest',partner=partner,
                                             after=now))
            except Exception as error:
                if (isinstance(error,OverBudget) and error.minute and due and epoch==self.epoch and profile['name']==whose):
                    self.quest_due=due   # only the minute's room turned it away: they choose once there is room (until it lapses)
                    self.quest_again=now+QUEST_AGAIN_SECONDS
                self._set(last_action='They chose no lead to follow: '+str(error)[:120])
        if self.change_pending and self.change_pending[0].done():
            future,whose,epoch=self.change_pending[:3]
            self.change_pending=None
            try:
                changed=future.result()
                if epoch!=self.epoch or profile['name']!=whose:
                    raise ValueError('the game stands elsewhere now')
                quest=self.profile.quest_update(changed=changed)
                self._loyal_note(quests.changed_record(whose,quest,changed),context)
                self._tell(quests.changed_notice(whose))
            except Exception as error:
                if isinstance(error,OverBudget) and error.minute and epoch==self.epoch and profile['name']==whose:
                    self.change_again=now+QUEST_AGAIN_SECONDS   # only the minute's room turned it away: asked again shortly
                self._set(last_action='They said nothing of what it changed in them: '+str(error)[:120])
        again=getattr(self,'change_again',None)
        if again is not None and now>=again and not self.change_pending:
            self.change_again=None
            quest,thread=profile.get('quest'),profile.get('thread')
            client=self.client_factory(profile['game_client_id']) if profile['game_client_id'] else None
            if (quest and quest['done'] and not quest.get('changed') and thread and threads.done(thread) and client is not None
                    and hasattr(client,'quest_change')):
                self.change_pending=(self.life_executor.submit(client.quest_change,profile,quest,thread,self._partner_name()),
                                     profile['name'],self.epoch)
        due=self.quest_due
        if not due or self.quest_pending or now<(getattr(self,'quest_again',None) or 0):
            return
        if now>due[1] or quests.is_open(profile.get('quest')) or threads.done(profile.get('thread')) or not profile.get('thread'):
            self.quest_due=None
            return
        if (self.state['mode']!='player2' or not context.get('connected') or not profile.get('background',True)
                or not profile['game_client_id'] or not profile.get('sheet') or not profile.get('introduced')):
            return
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'start_quest'):
            self.quest_due=None
            return
        self.quest_due=None
        self.quest_pending=(self.life_executor.submit(client.start_quest,profile,profile['thread'],due[0],self._partner_name()),
                            profile['name'],self.epoch,due)

    def _quest_event(self,event,context,now,facts):
        """What the game has just shown, counted toward the leads of their quest. A lead done brings the next piece,
        found there; the last lead brings the rest of it. Settled, their partner is owed for it, and they are asked
        what it has changed in them. No lead done for a long stretch, and the trail goes cold."""
        profile=self.profile.snapshot()
        quest=profile.get('quest')
        if not quests.is_open(quest) or self.state['mode']!='player2':
            return
        name,partner=profile['name'],self._partner_name()
        if event=='look' and quests.lapsed(quest,float(profile.get('played') or 0)):
            quest=self.profile.quest_update(lapsed=True)
            self._loyal_note(quests.lapsed_record(name,quest),context)
            self._tell(quests.lapsed_notice(name,quest))
            return
        module=context.get('module') or ''
        moved=quests.advance(quest,event,dict(module=module,planet=planet_of(module),beaten=(facts or {}).get('beaten')))
        if not moved:
            return
        quest=self.profile.quest_update(moved)
        if not quest:
            return
        for _,lead in moved:
            if not lead['done']:
                continue
            last=all(l['done'] for l in quest['leads'])
            settle=ARRIVAL_SETTLE if lead['kind'] in ('place','world') else 0
            before=len(self.goal_to_say)
            thread=self._thread_release(quests.how_found(lead),context,now,partner,settle)
            while last and thread and not threads.done(thread):
                thread=self._thread_release(quests.how_found(lead),context,now,partner,settle)
            # The rest of it all at once is one discovery: they are given one opening, the last, which holds it all.
            fresh=self.goal_to_say[before:]
            self.goal_to_say[before:]=fresh[-1:]
            self._tell(quests.lead_notice(name,lead))
        thread=self.profile.snapshot().get('thread')
        if all(l['done'] for l in quest['leads']) or threads.done(thread):
            quest=self.profile.quest_update(done=True)
            self.profile.owe('to_partner',QUEST_OWED,quests.owed_cause(quest))
            client=self.client_factory(profile['game_client_id']) if profile['game_client_id'] else None
            if thread and threads.done(thread) and client is not None and hasattr(client,'quest_change') and not self.change_pending:
                self.change_pending=(self.life_executor.submit(client.quest_change,self.profile.snapshot(),quest,thread,partner),
                                     name,self.epoch)

    def _goal_given(self,chosen,why,born='',facts=None):
        profile=self.profile.snapshot()
        given=self.profile.set_goal(goals.first_goal(chosen,why,profile.get('played') or 0,born,facts))
        if given:
            # The player is told only that something is on their mind, and learns what by talking to them (the
            # owner agreed, 2026-11-14). They are given the opening to say it themselves.
            self._tell(goals.mind_notice(profile['name']))
            partner=(self.state['context'].get('leader') or {}).get('name') or ''
            self.goal_to_say.append(dict(occasion=goals.want_occasion(given,partner),kind='want',partner=partner,after=max(time.monotonic(),(getattr(self,'last_spoken',0) or 0)+60.0)))
            self._set(error='',last_action='They have set their heart on something: '+goals.aim(given)+'.')

    def _maybe_told(self,said):
        """They have just said something while their partner does not know what they have set their heart on: it is
        read, off to the side, whether that told them."""
        profile=self.profile.snapshot()
        slot=next((s for s in GOAL_SLOTS if profile.get(s) and not profile[s]['done'] and not profile[s]['known']),None)
        if (not said or not slot or self.told_pending or self.state['mode']!='player2' or not profile['game_client_id']):
            return
        goal=profile[slot]
        client=self.client_factory(profile['game_client_id'])
        if hasattr(client,'told_goal'):
            self.told_pending=(self.life_executor.submit(client.told_goal,profile['name'],goal,said),slot,goal['played'],goal['kind'])

    def _told_done(self):
        """What that reading came back with. Told, the player is told what it is, and from then on how it goes."""
        if not self.told_pending or not self.told_pending[0].done():
            return
        future,slot,played,kind=self.told_pending
        self.told_pending=None
        try:
            told=future.result()
        except Exception:
            return  # not read: it is read again the next time they say something
        goal=self.profile.snapshot().get(slot)
        if told is True and goal and (goal['played'],goal['kind'])==(played,kind):
            known=self.profile.goal_known(slot)
            if known:
                self._tell(goals.given_notice(self.profile.snapshot()['name'],known))

    def _goal_watch(self,context,now):
        """Each time they look: how things stand is counted toward an open want, and what has changed since the
        last look (a new world, a new level of theirs, someone joining, a long quiet stretch) may give rise to one."""
        if not context.get('connected'):
            return
        profile=self.profile.snapshot()
        if not profile.get('sheet'):
            return
        facts=self._goal_facts(context,profile)
        names=others_with_them(context) or []
        trust=(profile.get('bond') or {}).get('trust')
        seen,self.goal_seen=self.goal_seen,dict(planet=facts['planet'],level=facts['level'],names=names,trust=trust)
        if self.goal_quiet_from is None and profile.get('introduced'):
            self.goal_quiet_from=facts['played']
        self._goal_event('look',context,now,trust_fell=bool(seen) and type(trust) is int and type(seen['trust']) is int
                         and trust<seen['trust'])
        if not seen:
            return
        if facts['planet'] and facts['planet']!=seen['planet']:
            self._goal_event('arrival',context,now)
        if type(facts['level']) is int and type(seen['level']) is int and facts['level']>seen['level']:
            self._goal_event('level',context,now)
        new=[name for name in names if name not in seen['names']]
        if new:
            self._goal_event('joined',context,now,joined=new[0])
        held=[profile[slot] for slot in GOAL_SLOTS if profile.get(slot)]
        quiet_from=max([self.goal_quiet_from or 0]+[max(g['ended'],g['played']) for g in held])
        if (len([g for g in held if not g['done']])<len(GOAL_SLOTS) and self.goal_quiet_from is not None
                and now-self.last_goal_try>=120 and facts['played']-quiet_from>=GOAL_QUIET_MINUTES*60):
            self.last_goal_try=now
            self._goal_event('time',context,now)

    def _goal_fights(self,context,since):
        """Fights that have ended since they last looked (since: the newest they had seen), each as the witness
        wrote it down, never as anyone tells it."""
        name=self.profile.snapshot()['name']
        partner=(context.get('leader') or {}).get('name') or ''
        try:
            fresh=[e for e in self._memory().select(kinds=('fight',),limit=6) if e['id']>since]
        except Exception:
            return  # a memory fault does not stop them
        for entry in reversed(fresh):
            source=entry['source'] if isinstance(entry['source'],dict) else {}
            fell=source.get('fell') or []
            self._goal_event('fell' if name in fell or (source.get('leader') or partner) in fell else 'fight',context,time.monotonic(),
                             source=source,text=entry['text'],beaten=source.get('beaten') or {},
                             partner=source.get('leader') or partner)

    def _goal_done(self,context,slot='goal'):
        """It is met, once. Something moves between the two, with its cause; it goes into their record; the player
        is told; and they are given the opening to speak of it."""
        goal=self.profile.goal_done(slot)
        if not goal:
            return
        name=self.profile.snapshot()['name']
        partner=(context.get('leader') or {}).get('name') or ''
        moves=goals.MOVES[goal['kind']]
        if moves=='owe':
            self.profile.owe('to_partner',GOAL_OWED,goals.done_cause(goal))   # they were brought there, or given it
        else:
            self.profile.move_bond(moves,GOAL_TRUST if moves=='trust' else GOAL_REGARD,goals.done_cause(goal))
        try:
            self._memory().append('noted',goals.done_record(goal,name,partner or 'their partner'),how='saw',
                                  module=context.get('module') or '',people=[partner] if partner else [])
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        self._tell(goals.done_notice(name,goal))
        settled=time.monotonic()+(ARRIVAL_SETTLE if goal['kind'] in ('reach','home','worlds') else 0)
        self.notice_after=max(self.notice_after,settled)
        self.goal_to_say.append(dict(occasion=goals.done_occasion(goal,partner),kind='goal',partner=partner,after=settled))
        self._thread_event('met',context,time.monotonic(),{})
        self._set(last_action='What they had set their heart on is done: '+goals.aim(goal)+'.')

    def _maybe_goal_said(self,context,now):
        """Their goal has just been met. Whether they speak of it, and how, is theirs: it is put to them as an
        opening as soon as they are free, and is not held to the hourly rule."""
        met=next((opening for opening in self.goal_to_say if now>=opening['after']),None)
        if (not met or self.state['mode']!='player2' or not context.get('connected')
                or not context.get('actions_allowed') or self.pending or self.unanswered or self.talk
                or self.step is not None or self.plan or getattr(self,'attempt_line',None)):
            return
        self.goal_to_say.remove(met)
        profile=self.profile.snapshot()
        if profile.get('speaks_first','sometimes')!='sometimes' or not profile['game_client_id'] or not profile.get('sheet'):
            return
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'speak_first'):
            return
        recent=[e['text'] for e in reversed(self._memory().select(kinds=('arrival','fight','fell','party','conversation','opinion'),limit=6))]
        self.pending=(self.executor.submit(self._evidenced,client.speak_first,profile,[met['occasion']]+list(recent),met['occasion'],recent,met['partner']),self.epoch,
                      ('opening',dict(kind=met['kind'],module=context.get('module') or '')))
        self.last_think=now
        self._set(busy=True,error='',last_action='What they have set their heart on is on their mind.')

    def _first_look(self,context,now):
        """The first time they stand in the world, what is already in their record is marked as before their time:
        a fight already over is not theirs to judge, and what was said or where they had come to is no opening to
        speak. Done at once, whatever else they are busy with. (It used to wait until nothing was being thought
        over. Busy with their first questions of themselves, they then took the first fight after it for an old
        one and formed no view of it: found by the full run of checks, 2026-11-14.)"""
        if not context.get('connected') or (self.fight_seen is not None and self.heard_seen is not None):
            return
        try:
            record=self._memory()
            if self.fight_seen is None:
                latest=record.select(kinds=('fight',),limit=1)
                self.fight_seen=latest[0]['id'] if latest else 0
            if self.heard_seen is None:
                heard=record.select(kinds=('conversation',),limit=1)
                arrived=record.select(kinds=('arrival',),limit=1)
                newest=heard[0]['id'] if heard else 0
                self.heard_seen,self.arrival_seen=newest,(arrived[0]['id'] if arrived else 0)
                self.heard_latest,self.last_silence=(newest,now),now
        except Exception:
            return  # a memory fault does not stop them; it is tried again at the next look

    def _maybe_judge_fight(self,context,now):
        """A fight has just ended and is in their record. Having been in it, they form their own view: how it
        went, how the player fought and whether they were looked out for. Only fights that end while they are
        here, and never more than one view a minute. A deed the game has counted is judged first."""
        if not context.get('connected') or self.pending or self.unanswered:
            return
        try:
            latest=self._memory().select(kinds=('fight',),limit=1)
        except Exception:
            return  # a memory fault does not stop them
        newest=latest[0]['id'] if latest else 0
        if self.fight_seen is None:
            self.fight_seen=newest  # fights from before they were here are not theirs to judge now
            return
        if newest==self.fight_seen:
            return
        since,self.fight_seen=self.fight_seen,newest
        self.profile.trust_by_fight()  # they came through it beside their partner
        self.profile.fought_beside()   # and it is one more thing they have seen of them
        self._goal_fights(context,since)
        name,told=self.profile.snapshot()['name'],latest[0]['text']
        fell=next((part for part in told.split('. ') if 'fell during it' in part),'')
        if name in fell and 'All of them went down' in told:
            self.profile.owe('to_partner',2,'You went down in a fight and they saw it through.')
        profile=self.profile.snapshot()
        if (now-self.last_fight_view<FIGHT_VIEW_SECONDS or self.state['mode']!='player2' or not profile['game_client_id']
                or not profile.get('sheet')):
            return
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'after_fight'):
            return
        partner=self._partner_name()
        # What led up to it begins after the fight before it (seen 2026-11-19 on gpt-oss-120b: a fight on Manaan where
        # nobody fell was asked with the one before on Tatooine where they went down, and they judged that one again:
        # "You left me behind", and their stand moved for it).
        led=self._memory().select(kinds=('conversation','fight','fell'),limit=6)
        before=next((e['id'] for e in led if e['kind']=='fight' and e['id']!=latest[0]['id']),None)
        happened=[e['text'] for e in reversed(led) if before is None or e['id']>before]
        # Whether they went down themselves is said, from the game's record of the fight. Seen 2026-11-22 in the
        # hidden-game explorer on gpt-oss-120b: after fights nobody fell in, "Explorer1 ran off while I lay broken".
        # Only from the witness's own list of who fell: a fight written without it says nothing either way.
        source=latest[0].get('source') or {}
        if isinstance(source.get('fell'),list):
            happened.append('You yourself '+('went down in it.' if name in source['fell'] else 'did not go down in it.'))
        self.last_fight_view=now
        self.pending=(self.executor.submit(self._evidenced,client.after_fight,profile,happened,happened,partner),self.epoch,
                      ('appraise',dict(kind='fight',shift=0,partner=partner,happened=[latest[0]['text']],
                                       module=context.get('module') or '',asked=happened)))
        self.last_think=now
        self._set(busy=True,error='',last_action='They are taking in the fight that just ended.')

    def _opening(self,context,now):
        """What, if anything, gives them an opening to speak just now: (kind, what they are told of it), or None.
        Read from their own record: the player has finished talking with someone else, they have arrived
        somewhere, or nothing has been said between them for a long while. Each is an opening once."""
        record=self._memory()
        heard=record.select(kinds=('conversation',),limit=6)
        arrived=record.select(kinds=('arrival',),limit=1)
        newest_heard=heard[0]['id'] if heard else 0
        newest_arrival=arrived[0]['id'] if arrived else 0
        if self.heard_seen is None:
            # What was said and where they had come to before they were here is no opening now.
            self.heard_seen,self.arrival_seen,self.heard_latest,self.last_silence=newest_heard,newest_arrival,(newest_heard,now),now
            return None
        if newest_heard!=self.heard_latest[0]:
            self.heard_latest=(newest_heard,now)
        partner=self._partner_name()
        speaker_partner='Your partner' if partner=='your partner' else partner
        if newest_heard!=self.heard_seen and now-self.heard_latest[1]>=OVERHEARD_SETTLE:
            lines=[e['text'] for e in reversed(heard) if e['id']>self.heard_seen]
            self.heard_seen=newest_heard
            return 'overheard',(speaker_partner+' has just finished talking with someone else. You were standing there and heard it:\n'+
                                '\n'.join('- '+line for line in lines))
        if newest_arrival!=self.arrival_seen:
            self.arrival_seen=newest_arrival
            return 'arrival','You have just come somewhere new with '+partner+'. '+arrived[0]['text']
        if self.last_spoken is not None and now-max(self.last_spoken,self.last_silence)>=SILENCE_SECONDS:
            self.last_silence=now
            return 'silence','Neither of you has said anything for some minutes. You are walking on together.'
        return None

    def _maybe_speak_first(self,context,now):
        """Something has given them an opening to speak without being asked. Whether it is taken up is a roll;
        what they say, and whether they say anything, is theirs. Never while they are answering, while the player
        is waiting on them, on the conversation screen, or soon after anything was last said between them."""
        if (self.state['mode']!='player2' or not context.get('connected') or not context.get('actions_allowed')
                or self.pending or self.unanswered or self.talk
                or self.step is not None or self.plan or getattr(self,'attempt_line',None)):
            return
        profile=self.profile.snapshot()
        if profile.get('speaks_first','sometimes')!='sometimes' or not profile['game_client_id'] or not profile.get('sheet') \
                or not profile.get('introduced'):
            return
        try:
            opening=self._opening(context,now)
        except Exception:
            return  # a memory fault does not stop them
        if self.last_spoken is None:
            self.last_spoken=now  # they have only just got here
        if (not opening or now-self.last_spoken<OPENING_COOLDOWN or not self._may_speak_unasked()
                or (profile.get('bond') or {}).get('trust',LOW_TRUST)<LOW_TRUST   # they have nothing to say to someone they do not trust
                or self.chance()>=OPENING_CHANCE[opening[0]]):
            return
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'speak_first'):
            return
        partner=(context.get('leader') or {}).get('name') or ''
        recent=[e['text'] for e in reversed(self._memory().select(
            kinds=('arrival','fight','fell','party','conversation','opinion'),limit=6))]
        self.pending=(self.executor.submit(self._evidenced,client.speak_first,profile,[opening[1]]+list(recent),opening[1],recent,partner),self.epoch,
                      ('opening',dict(kind=opening[0],module=context.get('module') or '')))
        self.last_think=now
        self._set(busy=True,error='',last_action='Something is on their mind.')

    def _maybe_find_out(self,context,now):
        """A lie found out later. When the game has shown them something new of the player (what they said to
        someone else, a fight, someone falling) and they hold things the player told them on trust, a small call
        sets the one against the other. If it shows one to be untrue, that costs trust as any caught lie does, goes
        into their record, and they may bring it up themselves."""
        if self.found_pending and self.found_pending[0].done():
            future,claims,name=self.found_pending
            self.found_pending=None
            try:
                found=future.result()
            except Exception:
                found=None  # not answered: nothing is found out
            profile=self.profile.snapshot()
            if found and profile['name']==name and self.profile.found_untrue(claims[found[0]]):
                claim,shows=claims[found[0]],found[1].rstrip('. ')
                partner=(context.get('leader') or {}).get('name') or 'their partner'
                cost=self.profile.lie_caught(claim)
                self.profile.move_bond('trust',-cost,'They told you "'+claim[:100]+'" and you have since seen otherwise'+
                                       (': '+shows if shows else '')+'.')
                try:
                    self._memory().append('noted',name+' found out that '+partner+' had not told the truth, having said: "'+claim+
                                          '".'+(' What showed it: '+shows+'.' if shows else ''),how='concluded',
                                          module=context.get('module') or '',people=[partner] if partner!='their partner' else [])
                except Exception as error:
                    self._set(memory='Memory could not be written: '+str(error)[:160])
                self._set(last_action='They have found out that something you told them was not true.')
                self.found_to_raise=dict(claim=claim,shows=shows,partner=partner)
        if (self.found_pending or self.state['mode']!='player2' or not context.get('connected') or self.pending
                or self.unanswered or now-self.last_found<FOUND_OUT_SECONDS):
            return
        try:
            seen=self._memory().select(kinds=FOUND_OUT_KINDS,limit=8)
        except Exception:
            return  # a memory fault does not stop them
        newest=seen[0]['id'] if seen else 0
        if self.found_seen is None:
            self.found_seen=newest  # what happened before they were here is not set against anything
            return
        if newest==self.found_seen:
            return
        cur_module=str(context.get('module') or '')
        raw_claims=[c for c in self.profile.taken_on_trust() if _claim_active_here(c,cur_module)]
        claims=[c['line'] for c in raw_claims]
        prompt_claims=[
            (f"[Said at {c.get('place') or 'an earlier place'}, which you have since left] {c['line']}"
             if c.get('module') and cur_module and c.get('module')!=cur_module else c['line'])
            for c in raw_claims
        ]
        fresh=[entry['text'] for entry in reversed(seen) if entry['id']>self.found_seen]
        self.found_seen=newest
        if not claims:
            return
        profile=self.profile.snapshot()
        client=self.client_factory(profile['game_client_id']) if profile['game_client_id'] else None
        if not hasattr(client,'found_out'):
            return
        self.last_found=now
        partner=(context.get('leader') or {}).get('name') or ''
        self.found_pending=(self.life_executor.submit(client.found_out,profile['name'],prompt_claims,fresh,partner),claims,profile['name'])

    def _maybe_raise(self,context,now):
        """They have found out a lie. Whether they bring it up, and how, is theirs: it is put to them as an opening
        to speak, as soon as they are free. It is not held to the hourly rule: this has changed how they see the
        player. Someone who no longer trusts the player at all has nothing to say to them."""
        found=self.found_to_raise
        if (not found or self.state['mode']!='player2' or not context.get('connected') or not context.get('actions_allowed')
                or self.pending or self.unanswered or self.talk):
            return
        self.found_to_raise=None
        profile=self.profile.snapshot()
        if (profile.get('speaks_first','sometimes')!='sometimes' or not profile['game_client_id'] or not profile.get('sheet')
                or (profile.get('bond') or {}).get('trust',LOW_TRUST)<LOW_TRUST):
            return
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'speak_first'):
            return
        occasion=('You have just realised that something '+found['partner']+' told you was not true. They said: "'+found['claim']+
                  '" You took them at their word then.'+(' What has shown you otherwise: '+found['shows']+'.' if found['shows'] else '')+
                  ' It has cost them some of your trust. You may bring it up now, in your own manner, or keep it to yourself for the present.')
        recent=[e['text'] for e in reversed(self._memory().select(kinds=('arrival','fight','fell','party','conversation','opinion'),limit=6))]
        self.pending=(self.executor.submit(self._evidenced,client.speak_first,profile,[occasion]+list(recent),occasion,recent,found['partner']),self.epoch,
                      ('opening',dict(kind='found_out',module=context.get('module') or '')))
        self.last_think=now
        self._set(busy=True,error='',last_action='Something you told them is on their mind.')

    def _maybe_ship_talk(self,context,now):
        """A talk aboard (approved idea 5, company.py). With the other companion here, on the ship between worlds, and
        something behind them since the last talk, one of them may turn to the other about it. One talk a boarding,
        taken in turn; the player may listen or join. It is not held to the hourly rule, which is about starting to
        talk to the player."""
        if (self.company is None or self.state['mode']!='player2' or not context.get('connected')
                or not context.get('actions_allowed') or self.pending or self.unanswered or self.peer_waiting or self.talk):
            return
        aboard=(context.get('module') or '').lower()==SHIP_MODULE
        if self.ship_mark is not None and not aboard:
            return
        try:
            record=self._memory()
            arrived=record.select(kinds=('arrival',),limit=1)
            newest=record.select(limit=1)
        except Exception:
            return  # a memory fault does not stop them
        boarding=arrived[0]['id'] if arrived else 0
        if self.ship_mark is None:
            # What happened before they were here is not theirs to talk over, and a boarding they began on is no boarding.
            self.ship_mark,self.ship_boarding=(newest[0]['id'] if newest else 0),(boarding,None if aboard else now)
            return
        profile=self.profile.snapshot()
        own=profile['name']
        if (profile.get('speaks_first','sometimes')!='sometimes' or not profile['game_client_id'] or not profile.get('sheet')
                or not profile.get('introduced') or not self.company.others(own)):
            return
        if self.ship_boarding is None or self.ship_boarding[0]!=boarding:
            # A new boarding. Whether it is talked over is rolled once for it (None: this one lets it pass).
            self.ship_boarding=(boarding,now if self.chance()<SHIP_CHANCE else None)
        if self.ship_boarding[1] is None or now-self.ship_boarding[1]<SHIP_SETTLE:
            return
        if self.company.ship_talk_lately():
            # This boarding has had its talk, from one of them: what is behind them now has been talked over.
            self.ship_boarding=(boarding,None)
            self.ship_mark=max(self.ship_mark,newest[0]['id'] if newest else 0)
            return
        try:
            behind=[e for e in record.select(kinds=SHIP_KINDS,limit=10) if e['id']>self.ship_mark]
        except Exception:
            return
        behind=[e for e in behind if e['id']!=boarding]   # coming aboard is not itself something to talk over
        if not behind:
            self.ship_boarding=(boarding,None)
            return
        other=self.company.claim_ship_talk(own)
        if not other:
            return   # the other may open it, or this one will once the other has had the chance
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'speak_first'):
            self.company.release_ship_talk(own)
            return
        self.ship_asked=(boarding,self.ship_mark)   # given back if the call is turned away unanswered
        self.ship_boarding=(boarding,None)
        self.ship_mark=max(e['id'] for e in behind)
        partner=(context.get('leader') or {}).get('name') or ''
        happened=[e['text'] for e in reversed(behind)]
        occasion=('You have just come aboard the ship with '+(partner or 'your partner')+' and '+other+
                  '. You may turn to '+other+' and talk over what you have been through, or let it pass.')
        self.pending=(self.executor.submit(self._evidenced,client.speak_first,profile,[occasion]+list(happened),occasion,happened,partner,to=other),self.epoch,
                      ('opening',dict(kind='ship',module=context.get('module') or '',to=other)))
        self.last_think=now
        self._set(busy=True,error='',last_action='Aboard, they are thinking over what they have been through with '+other+'.')

    def _maybe_diary(self,context,now):
        """Their journal (approved idea 6, diary.py): when enough has happened since the last entry, they write the
        next one in their own time. It is their life between conversations, so it follows that choice of theirs."""
        if self.diary_pending and self.diary_pending[0].done():
            future,whose,upto,place,epoch=self.diary_pending
            self.diary_pending=None
            try:
                got=future.result()
                if epoch!=self.epoch or self.profile.snapshot()['name']!=whose:
                    raise ValueError('the game stands elsewhere now')
                kept=self.profile.add_diary(got['title'],got['entry'],place,upto)
                self._set(last_action='They wrote in their journal: '+kept['title']+'.')
            except Exception as error:
                self._set(last_action='No journal entry was written: '+str(error)[:120])
            self.diary_last=now
        if self.diary_last is None:
            self.diary_last=now   # they have only just got here: time is counted from now
        if (self.diary_pending or self.state['mode']!='player2' or not context.get('connected')):
            return
        profile=self.profile.snapshot()
        if (not profile.get('background',True) or not profile['game_client_id'] or not profile.get('sheet')
                or not profile.get('introduced')):
            return
        try:
            record=self._memory()
            behind=[e for e in record.select(kinds=diaries.KINDS,limit=diaries.LOOKED_AT) if e['id']>profile.get('diary_mark',0)]
            arrived=record.select(kinds=('arrival',),limit=1)
        except Exception:
            return  # a memory fault does not stop them
        aboard=((context.get('module') or '').lower()==SHIP_MODULE and bool(arrived)
                and arrived[0]['id']>profile.get('diary_mark',0))
        if not behind or not diaries.due(len(behind),now-self.diary_last,aboard):
            return
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'write_diary'):
            return
        partner=(context.get('leader') or {}).get('name') or ''
        others=list(self.company.others(profile['name'])) if self.company is not None else []
        last=(profile.get('diary') or [{}])[-1].get('entry','')
        said=diaries.said_lines(profile.get('history'),profile['name'],partner)
        happened=[e['text'] for e in reversed(behind)]
        self.diary_pending=(self.life_executor.submit(self._evidenced,client.write_diary,profile,happened,happened,said,partner,others,last),
                            profile['name'],max(e['id'] for e in behind),
                            (getattr(self.bridge,'last_place',None) or {}).get('areaName') or '',self.epoch)
        self.diary_last=now

    def _maybe_party_view(self,context,now):
        """Earned impressions of canonical party members (party_views.py): after hearing them speak or fighting beside
        them, the companion forms a grounded view in the background and keeps it in their record."""
        pending=getattr(self,'party_view_pending',None)
        if pending and pending[0].done():
            future,whose,member,upto,module,epoch=pending
            self.party_view_pending=None
            try:
                view_text=future.result()
                if epoch!=self.epoch or self.profile.snapshot()['name']!=whose:
                    raise ValueError('the game stands elsewhere now')
                self._memory().append('opinion',party_views.record_entry(whose,member,view_text),how='concluded',
                                      module=module,people=[member],source=dict(party_view=member,upto=upto))
                self._set(last_action='They formed an impression of '+member+'.',memory=self._memory_line())
                self.party_view_after=now+15
            except Exception as error:
                self._set(last_action='No impression of '+member+' was formed: '+str(error)[:120])
                self.party_view_after=now+party_views.RETRY_SECONDS
            return
        if (pending or now<getattr(self,'party_view_after',0.0) or self.state['mode']!='player2'
                or not context.get('connected') or self.pending or self.unanswered or self.talk):
            return
        profile=self.profile.snapshot()
        if (not profile.get('background',True) or not profile['game_client_id'] or not profile.get('sheet')
                or not profile.get('introduced')):
            return
        party_with_you=context.get('party_with_you') or []
        if not party_with_you:
            return
        exclude={profile['name'],(context.get('leader') or {}).get('name') or ''}
        exclude|=set(getattr(self.bridge,'seats_seen',None) or ())
        if self.company is not None:
            exclude|=set(self.company.others(profile['name']))
        try:
            record=self._memory()
            due=party_views.due_member(record,party_with_you,exclude=exclude,
                                       now_played=int(profile.get('played') or record.last_played or 0))
        except Exception:
            return
        if not due:
            self.party_view_after=now+15
            return
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'form_party_view'):
            return
        self.party_view_pending=(self.life_executor.submit(client.form_party_view,profile,due['member'],due['evidence'],
                                                           due['previous']),
                                 profile['name'],due['member'],due['upto'],context.get('module') or '',self.epoch)
        self.party_view_after=now+party_views.RETRY_SECONDS

    def _show_journal(self,page=0,opened=False):
        """Put an entry of their journal on the conversation screen. opened: from the row of the conversation, so the
        player has now read what is new, and they know it (the record says so; what they make of it is theirs).
        False when the screen cannot be opened."""
        try:
            stats=self.bridge.player_stats() or {}
            profile=self.profile.snapshot()
            spec,rows=talking.journal_exchange(profile['name'],profile.get('diary') or [],page,stats.get('tag',''))
            state=self.bridge.talk_open(talking.encode(spec))
        except (ValueError,RuntimeError,AttributeError) as error:
            self.talk=None
            self._set(last_action='The conversation screen could not be opened ('+str(error)[:90]+').')
            return False
        self.talk=dict(phase='choosing',rows=rows,opened=state.get('opened'))
        if opened and self.profile.read_diary():
            try:
                self._memory().append('noted',self._partner_name()+' read your journal, up to your newest entry.',how='saw',
                                      people=[self._partner_name()],module=self.state['context'].get('module') or '')
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
        return True

    def _may_speak_unasked(self,view=None):
        """Whether they may begin talking now without being spoken to: once an hour at most, unless what has just
        happened (view: their own judgement of a deed or a fight) changed how they see the player substantially."""
        dramatic=bool(view) and ((view.get('matters') or 0)>=3 or view.get('shaken') in ('troubled','changed'))
        return dramatic or time.monotonic()-self.last_unprompted>=UNPROMPTED_SECONDS

    def _take_opening(self,opening,line):
        """What they chose to say, unasked. It is said, and kept as said; silence is kept as nothing at all."""
        if not line:
            if opening['kind']=='ship' and self.company is not None:
                self.company.release_ship_talk(self.profile.snapshot()['name'])
            self._set(error='',last_action='They had an opening to speak and let it pass.')
            return
        if opening['kind']=='ship':
            # Said to the other companion, aboard: not a start of talk with the player, so the hourly rule is untouched.
            # The other hears it aloud (_hear_companions) and answers it (company.py).
            self.profile.record_turn('[Nobody had spoken to you. Aboard the ship you turned to '+opening['to']+
                                     ', who travels with you, about what you had been through.]',line,[])
            try:
                self._memory().append('said_self','"'+line+'" (to '+opening['to']+')',how='said',module=opening['module'],
                                      people=[opening['to']])
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
            self._set(error='',last_action='Aboard, they turned to '+opening['to']+'.')
            if self.bridge.guest:
                self._say(line)
            return
        self.last_spoken=self.last_unprompted=time.monotonic()
        for pending_open in self.goal_to_say:
            if isinstance(pending_open,dict) and isinstance(pending_open.get('after'),(int,float)):
                pending_open['after']=max(pending_open['after'],self.last_spoken+180.0)
        about=OPENED_ABOUT.get(opening['kind'],'what was on your mind')
        self.profile.record_turn('[Nobody had spoken to you. You spoke first, about '+about+'.]',line,[])
        self._maybe_told(line)
        try:
            self._memory().append('said_self','"'+line+'"',how='said',module=opening['module'])
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        self._set(error='',last_action='They spoke first.')
        if self.bridge.guest:
            self._say(line)

    def _weigh_talk(self,line,inner):
        """After a reply: if the reader took the player's line as pressure or as an offer, it is weighed by a small
        call of its own, in the background. Nothing is asked for a line read as anything else."""
        read,self.attempt_read=self.attempt_read,None
        side=TALK_DEED_TRIGGER.get(read[1]) if read and read[0]==line else None
        if (not side or line.startswith('[') or self.deed_pending or not getattr(self.bridge,'count_deed',None)
                or time.monotonic()-self.last_talk_deed[side]<TALK_DEED_SECONDS):
            return
        profile=self.profile.snapshot()
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'weigh_line'):
            return
        partner=((self.state['context'].get('leader') or {}).get('name')) or 'Partner'
        before=[(profile['name'] if turn['role']=='assistant' else partner)+': '+turn['content'][:200]
                for turn in profile['history'][-6:-2] if not turn['content'].startswith('[')]
        self.deed_pending=(self.life_executor.submit(client.weigh_line,line,before),line,side,(inner or {}).get('landed'))

    def _finish_weighing(self):
        """A weighed line: if it is a threat or a kindness of the side its reading allowed, and (for a threat)
        they did not laugh at it, the game's own script moves the player."""
        if not self.deed_pending or not self.deed_pending[0].done():
            return
        future,line,side,landed=self.deed_pending
        self.deed_pending=None
        try:
            weighs=future.result()
        except Exception:
            return  # not weighed: nothing is counted
        if TALK_DEED_SIDE.get(weighs)!=side or (side=='dark' and landed in TALK_DEED_LAUGHED):
            return
        if weighs=='jest' and landed not in TALK_DEED_HURT:
            return  # said lightly and it did not hurt them: a joke between them, whether or not they laughed
        if weighs in ('kindness','sacrifice'):
            try:  # what was done for them is owed, whether or not the game also counts it for the light
                self.profile.owe('to_partner',2 if weighs=='sacrifice' else 1,
                                 ('They gave something up for you: "' if weighs=='sacrifice' else 'They did you a kindness: "')+
                                 ' '.join(line.split())[:100]+'"')
            except ValueError as error:
                self._set(error=str(error))
        counted=self._count_talk_deed(line,weighs)
        if counted:
            self._set(last_action=counted.strip())

    def _count_talk_deed(self,line,took):
        """What the player said to the companion counts for the player: the game's own script for such a choice is
        run on the host and the game moves the player. Returns what to tell the panel ('' when nothing was counted)."""
        script,deed=TALK_DEED_SCRIPT.get(took),TALK_DEED_SIDE.get(took)
        count=getattr(self.bridge,'count_deed',None)
        now=time.monotonic()
        if not script or not count or not self.bridge.guest or now-self.last_talk_deed[deed]<TALK_DEED_SECONDS:
            return ''
        if not count(script):
            return ''
        self.last_talk_deed[deed]=now
        self.own_shift_until=now+30
        name=self.profile.snapshot()['name']
        partner=((self.state['context'].get('leader') or {}).get('name')) or 'Their partner'
        try:
            self._memory().append('noted',partner+' said something to '+name+' that counted toward the '+deed+' side: "'+
                                  ' '.join(line.split())[:160]+'"',how='heard',module=self.state['context'].get('module') or '',
                                  people=[partner] if partner!='Their partner' else [])
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        return ' What you said to them counted toward the '+deed+' side.'

    def _write_life(self,now):
        """Their autobiography, a piece at a time in the background: first the bones, then a chapter per call.
        A reply always goes first: nothing is begun while they are answering or the player is waiting."""
        if self.life_pending and self.life_pending[0].done():
            future,step,name=self.life_pending
            self.life_pending=None
            profile=self.profile.snapshot()
            # Still wanted: the bones while there are none, a chapter while it is unwritten (whatever is next now).
            wanted=next_step(profile)=='skeleton' if step=='skeleton' else step in unwritten(profile)
            if profile.get('sheet') and profile['name']==name and wanted:
                try:
                    written=future.result()
                    if step=='skeleton':
                        self.profile.begin_life(written,roll_hidden(sensitive=self.life_roll),explicit=self.life_roll is not None)
                    else:
                        self._keep_chapter(step,written)
                except Exception as error:
                    self.life_tries[step]=self.life_tries.get(step,0)+1
                    if step!='skeleton' and self.life_tries[step]>=LIFE_TRIES:
                        self._keep_chapter(step,fallback_chapter(profile,profile['life'],step))
                    self._set(memory='A piece of their life was not written ('+str(error)[:100]+').')
        profile=self.profile.snapshot()
        step=next_step(profile,self.life_first)
        if (self.life_pending or not step or self.state['mode']!='player2' or not profile['game_client_id'] or self.pending
                or self.unanswered or self.talk or (self.state.get('context') or {}).get('fighting')
                or now-self.last_life<LIFE_PACE_SECONDS or now-self.last_think<LIFE_THINK_QUIET
                or (step=='skeleton' and self.life_tries.get(step,0)>=LIFE_TRIES)):
            return
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'write_life_bones'):
            return
        self.last_life=now
        call=(client.write_life_bones,profile) if step=='skeleton' else (client.write_life_chapter,profile,step)
        self.life_pending=(self.life_executor.submit(*call),step,profile['name'])

    def _life_after(self,message,reply,read):
        """After a reply to the player's own line, two small questions are asked in the background (life.py). Was
        the player asking about a part of their life that is not written yet? Then it is written next. Did the
        reply tell something from a chapter that had come back to them? Then what they said goes into the
        panel's journal. Neither is asked when there is nothing it could be about."""
        recalled,self.life_recalled=self.life_recalled,None
        if message.startswith('['):
            return
        profile=self.profile.snapshot()
        if not profile['game_client_id']:
            return
        client=self.client_factory(profile['game_client_id'])
        left=unwritten(profile)
        if read=='ask' and left and hasattr(client,'life_asked'):
            self.life_sides.append((self.life_executor.submit(client.life_asked,profile['name'],message,left),'asked',profile['name']))
        chapters=(profile.get('life') or {}).get('chapters') or {} if isinstance(profile.get('life'),dict) else {}
        back=[key for key in (recalled[1] if recalled and recalled[0]==message else []) if key in chapters]
        # A chapter that holds another version can be told, either way, without having come back to them: what it
        # says is on their sheet. So when the player was trying to get something out of them it is always asked about.
        guarded=[key for key in chapters if chapters[key].get('public') and key not in back] if read in ('ask','persuade','pressure') else []
        came={key:chapters[key] for key in back+guarded}
        if came and hasattr(client,'life_told'):
            self.life_sides.append((self.life_executor.submit(client.life_told,profile['name'],reply,came),'told',(profile['name'],reply)))

    def _life_sides_done(self):
        """What those small questions came back with. One that failed moves nothing and writes nothing."""
        waiting=[]
        for future,kind,about in self.life_sides:
            if not future.done():
                waiting.append((future,kind,about))
                continue
            try:
                answer=future.result()
            except Exception:
                continue
            profile=self.profile.snapshot()
            if kind=='asked':
                if answer and profile['name']==about and answer in unwritten(profile):
                    self.life_first=answer
            elif profile['name']==about[0] and isinstance(answer,dict):
                for key in answer.get('told') or []:
                    self.profile.note_told(key,about[1],cover=key in (answer.get('other') or []),
                                           truth=key in (answer.get('true') or []))
        self.life_sides=waiting

    def _keep_chapter(self,key,chapter):
        """A chapter of their life is kept in their profile and in their record, where the search by meaning
        finds it when what is said bears on it."""
        self.profile.set_life_chapter(key,chapter)
        try:
            self._memory().append('life',record_text(key,chapter),how='lived',people=chapter.get('people') or [],
                                  source=dict(chapter=key,tell=chapter.get('tell','freely')))
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _play_clock(self,now,save=False):
        """Counts time with them in the game into their profile."""
        if self.last_play_tick is not None and self.bridge.host and self.bridge.guest and self.state.get('connected'):
            self.played_unsaved+=min(max(now-self.last_play_tick,0),PLAY_TICK_MOST)
        self.last_play_tick=now
        if self.played_unsaved>=PLAY_SAVE_SECONDS or (save and self.played_unsaved>0):
            added=self.played_unsaved
            self.profile.add_played(added)
            self.played_unsaved=0.0
            self.profile.trust_by_time()  # time together with no cause for doubt earns trust, slowly
            force_bond.tick_bond_progress(self,added,self.state.get('context') or {})

    def _refused(self,message,reply):
        """Asked something that would cost them, or threatened, and nothing was done in the game. Whether that was
        a refusal is read from what they answered, off to the side, and only when something hangs on it (a score
        they hold, a want to hold their own): many things asked of them have nothing in the game to be done, and
        agreeing to one of those is no refusal. A mind that cannot be asked: their doing nothing is taken for it."""
        profile=self.profile.snapshot()
        hangs=self.profile.open_score() or any((profile.get(slot) or {}).get('kind')=='ground' and not profile[slot]['done']
                                               for slot in GOAL_SLOTS)
        if not hangs:
            return
        said=' '.join(message.split())[:100]
        client=self.client_factory(profile['game_client_id']) if profile['game_client_id'] and self.state['mode']=='player2' else None
        if reply and hasattr(client,'refused'):
            self.refusals.append((self.life_executor.submit(client.refused,profile['name'],message,reply),said))
        else:
            self._refusal(said)

    def _refusal(self,said):
        self._goal_event('refused',self.state['context'],time.monotonic())
        if self.profile.settle_score():
            self._noted('refused their partner ("'+said+'"), and with that a score they had held was settled.')

    def _refusals_done(self):
        """What those readings came back with. One that was not read counts for nothing."""
        waiting=[]
        for future,said in self.refusals:
            if not future.done():
                waiting.append((future,said))
                continue
            try:
                if future.result() is True:
                    self._refusal(said)
            except Exception:
                pass
        self.refusals=waiting

    def _note_yes(self,message,intent,reply=''):
        """What their answer to something asked of them does to what is owed and held between them. Returns True
        when they were made to do it (a threat that worked): they then do the least that satisfies it.

        Asked and they set about it: a yes. It is counted (a yes makes the next one easier for a while); when it
        cost them something their partner owes them for it; and when their partner had called in a debt, the debt
        is paid. Pressed and they set about it: made to. A score is held for it. Asked something that would cost
        them and they do nothing: a refusal, which settles the oldest score they hold."""
        asked,self.ask_read=self.ask_read,None
        if message.startswith('['):
            return False
        called,self.favour_due=self.favour_due>0,max(0,self.favour_due-1)
        if not asked or asked[0]!=message:
            return False
        if asked[2] not in ASK_OWED:
            # Read as an order or a threat, yet as asking nothing: the two cannot both be so (seen on the free
            # model: "Then open that footlocker for me" was read so, and the debt it paid stayed unpaid). An order
            # asks at least a trifle.
            if asked[1] not in ('direct','pressure'):
                return False
            asked=(asked[0],asked[1],'trifle')
        said=' '.join(message.split())[:100]
        acted=intent['kind'] not in ('keep','wait')
        try:
            if asked[1]=='pressure' and acted:
                self.profile.hold_score('They made you do it under threat: "'+said+'"')
                self._noted('was made to do something under threat: "'+said+'"')
                self._goal_event('made',self.state['context'],time.monotonic())
                return True
            if asked[1]=='pressure':
                self._refused(message,reply)   # a threat, and nothing done: whether they refused it is read from their answer
            if asked[1]!='direct':
                return False
            if acted:
                yeses=self.profile.said_yes()
                owed=debt(self.profile.snapshot().get('bond'))['balance']
                if called and owed>0:
                    self.favour_due=0
                    self.profile.owe('by_partner',min(3,owed),'They called in what you owed them, and you paid it: "'+said+'"')
                    self._noted('paid what they owed their partner by doing what was asked: "'+said+'"')
                else:
                    if ASK_OWED[asked[2]]:
                        self.profile.owe('by_partner',ASK_OWED[asked[2]],'You did what they asked of you: "'+said+'"')
                    elif yeses%SMALL_THINGS==0:
                        # Nearly everything asked of them in this game is small ("open that", "come here"). One
                        # small thing after another adds up to something owed.
                        self.profile.owe('by_partner',1,'You have done one small thing after another for them.')
                        self._goal_event('errands',self.state['context'],time.monotonic())
                    if asked[2] in ASK_COSTLY and hurried(pressing(self.state['context'])):
                        # No time to weigh it: people remember afterwards who hurried them.
                        self.profile.owe('by_partner',1,'You gave way with no time to think it over: "'+said+'"')
            elif asked[2] in ASK_COSTLY:
                self._refused(message,reply)   # asked something that would cost them, and nothing done
        except ValueError as error:
            self._set(error=str(error))
        return False

    def _noted(self,what):
        """Something between the two goes into their record, in plain words, so that they know of it later."""
        try:
            self._memory().append('noted',self.profile.snapshot()['name']+' '+what,how='saw',
                                  module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _move_bond(self,inner,line,claimed=False,read=None):
        """What one of the player's lines did to their trust and regard. The model gave the words (how it landed,
        trust more or less); the sizes are fixed in profile.py, and each move is kept with the line that caused it.
        claimed: the reader took the line as stating a fact about the player or about what happened."""
        about='"'+' '.join(line.split())[:120]+'"'
        try:
            step=REGARD_STEP.get(inner.get('landed'),0)
            if step:
                self.profile.move_bond('regard',step,'They said '+about+' and it left you '+inner['landed']+'.',talk=True)
            # Owning up counts once for each lie they had caught, and not at all for one they had not. It comes first:
            # measured live, one person marked the player's own admission "not believed" (it was the old story they
            # had not believed), and the admission was charged as a third lie.
            owned=self.profile.own_up() if inner.get('owns_up') else None
            if inner.get('believed')=='no' and not owned and read!='offer':
                # They did not believe it. That costs trust once, by its own step, and is kept in their record with
                # what it went against, so that it can be brought up again.
                against=inner.get('doubt') or ''
                cost=self.profile.lie_caught(line)   # more each time: the first lie is a slip, a habit is a character
                self.profile.move_bond('trust',-cost,'They told you '+about+' and you did not believe it'+
                                       (': '+against.rstrip('. ') if against else '')+'.')
                name=self.profile.snapshot()['name']
                partner=((self.state['context'].get('leader') or {}).get('name')) or 'their partner'
                try:
                    self._memory().append('noted',name+' did not believe '+partner+', who said: '+about+
                                          ('. It went against: '+against.rstrip('. ')+'.' if against else '.'),
                                          how='concluded',module=self.state['context'].get('module') or '',
                                          people=[partner] if partner!='their partner' else [])
                except Exception as error:
                    self._set(memory='Memory could not be written: '+str(error)[:160])
                return
            if claimed and inner.get('believed') in ('yes','unsure') and not owned and not _is_non_factual_claim(line,read):
                ctx_now=self.state.get('context') or {}
                self.profile.take_on_trust(line,module=str(ctx_now.get('module') or ''),place=str(ctx_now.get('area') or ''))  # they could not check it: it may yet be found out (_maybe_find_out)
            # The lie was paid for when it was caught: admitting it is not charged for again.
            step=TRUST_STEP.get(inner.get('trust'),0)
            if step and not (owned and step<0):
                self.profile.move_bond('trust',step,'They said '+about+' and you trusted them '+('more' if step>0 else 'less')+' for it.')
            if owned:
                self.profile.move_bond('trust',OWNED_UP_STEP,'They owned up to one of the lies you had caught them in.' if owned['others']
                                       else 'They owned up to having lied when they said "'+owned['line']+'".')
        except ValueError as error:
            self._set(error=str(error))

    def _bond_from_view(self,seen,view):
        """What a deed they witnessed did to their trust and regard: by how much it mattered to them (0 to 3),
        and trust only when it mattered most."""
        matters=view.get('matters') if type(view.get('matters')) is int else 0
        way=dict(approve=1,disapprove=-1).get(view.get('feeling'),0)
        if not way or matters<=0:
            return
        told=': '+seen['happened'][-1].rstrip('. ') if seen.get('happened') else ''
        cause=('You came through a fight with '+seen['partner']+told+'.' if seen.get('kind')=='fight' else
               'You saw what '+seen['partner']+' did'+told+'.')
        try:
            self.profile.move_bond('regard',way*min(3,matters),cause)
            if matters>=3:
                self.profile.move_bond('trust',1 if way>0 else -2,cause)
        except ValueError as error:
            self._set(error=str(error))

    def _maybe_appraise_again(self,context,now):
        """A view of a fight or a deed the minute had no room for: asked again, with what they saw then, once they are
        free, until APPRAISE_KEEP_SECONDS from when it was first turned away."""
        again=self.appraise_again
        if not again or now<again['at']:
            return
        if now>again['until'] or again['epoch']!=self.epoch or self.state['mode']!='player2':
            self.appraise_again=None
            return
        if not context.get('connected') or self.pending or self.unanswered or self.talk:
            return
        profile=self.profile.snapshot()
        seen=again['seen']
        fight=seen.get('kind')=='fight'
        client=self.client_factory(profile['game_client_id']) if profile['game_client_id'] and profile.get('sheet') else None
        if client is None or not hasattr(client,'after_fight' if fight else 'appraise'):
            self.appraise_again=None
            return
        self.appraise_again=None
        call=(self.executor.submit(self._evidenced,client.after_fight,profile,seen['asked'],seen['asked'],seen['partner']) if fight else
              self.executor.submit(self._evidenced,client.appraise,profile,seen['asked'],seen['asked'],seen['partner'],seen['shift']))
        self.pending=(call,self.epoch,('appraise',seen,again['until']))
        self.last_think=now
        self._set(busy=True,error='',last_action='They take in what they had no room to before.')

    def _take_appraisal(self,seen,view):
        """Their view goes into their record. Whether it moves their own stand is decided here, by rule:
        the model says how deep it went; the number is kept by code and never moves without a recorded cause."""
        name=self.profile.snapshot()['name']
        fight=seen.get('kind')=='fight'
        way='dark' if seen['shift']<0 else 'light'
        cause=(('A fight ended'+(': '+seen['happened'][-1].rstrip('. ') if seen['happened'] else '') if fight else
                seen['partner']+' did something that counted toward the '+way+' side'+
                ('. Last heard: '+seen['happened'][-1] if seen['happened'] else ''))+'. '+name+' thought: "'+view['thought']+'"')
        try:
            played=self._memory().last_played
            self._memory().append('opinion',name+' thought, '+('after the fight' if fight else 'of what '+seen['partner']+' did')+
                                  ': "'+view['thought']+'"',
                                  how='concluded',module=seen['module'],people=[seen['partner']],
                                  source=dict(feeling=view['feeling'],matters=view['matters'],shift=seen['shift'],
                                              touches=view.get('touches','')))
        except Exception as error:
            played=None
            self._set(memory='Memory could not be written: '+str(error)[:160])
        self._bond_from_view(seen,view)
        action='They '+dict(approve='approved of',disapprove='disapproved of',mixed='had mixed feelings about',
                            indifferent='were indifferent to')[view['feeling']]+(
                                ' how the fight went.' if fight else ' what '+seen['partner']+' did.')
        moved=None
        if view['toward'] in ('lighter','darker'):
            if view['shaken']=='changed':
                moved=self.profile.shift_alignment(view['toward'],CHANGED_STEP,cause,played)
            elif view['shaken']=='troubled' and self.profile.press_alignment(view['toward'],cause)>=TROUBLES_TO_MOVE:
                moved=self.profile.shift_alignment(view['toward'],TROUBLED_STEP,
                                                   'The last of several things that troubled them. '+cause,played)
        if moved and moved[0] is not None and moved[0]!=moved[1]:
            action+=' It moved where they stand: '+str(moved[0])+' to '+str(moved[1])+'.'
            try:
                self._memory().append('noted',name+"'s own stand moved toward the "+('light' if view['toward']=='lighter' else 'dark')+
                                      ' ('+str(moved[0])+' to '+str(moved[1])+'). '+cause,how='concluded',module=seen['module'])
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
        speaks=bool(view['say']) and self._may_speak_unasked(view)
        if view['say'] and not speaks:
            action+=' They kept what they made of it to themselves.'  # they have spoken unasked within the hour
        self._set(error='',last_action=action)
        if speaks:
            self.last_spoken=self.last_unprompted=time.monotonic()
            for pending_open in self.goal_to_say:
                if isinstance(pending_open,dict) and isinstance(pending_open.get('after'),(int,float)):
                    pending_open['after']=max(pending_open['after'],self.last_spoken+180.0)
            # What they choose to say about it is part of the conversation, so a later reply knows it was said.
            self.profile.record_turn('[A fight has just ended.]' if fight else '[You watched what '+seen['partner']+' just did.]',
                                     view['say'],[])
            if self.bridge.guest:
                self._say(view['say'])

    # Doing: what came of something they tried

    def _watch_attempt(self,context,now):
        """They tried a lock, a terminal or some other thing in the world. What the game then says and shows
        (refused and why; unlocked; opened; nothing changed) goes into their record and is told to them as a
        stage direction, so that what they say about it is what happened and not what they hoped."""
        attempt=getattr(self.bridge,'last_attempt',None)
        told=getattr(self,'attempt_line',None)
        if attempt and self.step is None and self._in_fight(context):
            self.bridge.last_attempt=None
            if not self.task and not getattr(self,'explicit_wait',False) and self.intent['kind'] not in ('follow','wait'):
                self.intent=dict(kind='follow',target_id=None,skill=None)
            line='started toward '+attempt['name']+', then broke off because a fight began.'
            self._set(last_action='They '+line)
            told=self.attempt_line='You '+line
            attempt=None
        if attempt and self._here(context):
            target=next((x for x in context.get('nearby',[]) if x.get('id')==attempt['id']),None)
            guest_ch=getattr(self.bridge,'guest',None)
            own_pos=(context.get('own') or {}).get('pos')
            if (hasattr(guest_ch,'cmd') and attempt.get('type')!='door' and not attempt.get('refused')
                    and isinstance(own_pos,(list,tuple)) and target and (target.get('dist') or 99)>loot.REACH):
                if attempt.get('reissue_at') and now>=attempt['reissue_at']:
                    attempt.pop('reissue_at',None)
                    cmd_verb='coopskill '+str(attempt['skill']) if attempt['kind']=='use_skill' else 'coopuse'
                    try:
                        guest_ch.cmd(f"{cmd_verb} {attempt['id']}")
                    except Exception:
                        pass
                elif now-attempt['since']>=2.2:
                    prev_p=attempt.get('check_pos')
                    if prev_p is None:
                        attempt['check_pos'],attempt['check_at']=list(own_pos),now
                    elif math.hypot(own_pos[0]-prev_p[0],own_pos[1]-prev_p[1])>0.4:
                        dt=min(2.5,max(0.0,now-attempt.get('check_at',now)))
                        bonus=float(attempt.get('walk_bonus') or 0.0)
                        if bonus<20.0:
                            add=min(dt,20.0-bonus)
                            attempt['since']+=add
                            attempt['walk_bonus']=bonus+add
                            if self.step and 'since' in self.step:
                                self.step['since']+=add
                        attempt['check_pos'],attempt['check_at']=list(own_pos),now
                    elif now-attempt.get('check_at',now)>=2.2:
                        way_door=next((d for d in context.get('nearby',[])
                                       if d.get('type')=='door' and d.get('open') is False and (d.get('dist') or 99)<=3.2),None)
                        if way_door and not way_door.get('locked') and attempt.get('opened_way_door')!=way_door.get('id'):
                            attempt['opened_way_door']=way_door.get('id')
                            attempt['reissue_at']=now+1.4
                            attempt['since']+=5.0
                            attempt['check_at']=now+2.0
                            try:
                                guest_ch.cmd('coopdoor '+str(way_door['id']))
                            except Exception:
                                pass
                            return
                        if way_door and way_door.get('locked'):
                            attempt['refused']='a locked door stood in the way'
            late=now-attempt['since']>12+(attempt.get('far') or 0)
            unlocked=bool(attempt.get('locked') and target and target.get('locked') is False)
            opened=bool(not attempt.get('open') and target and target.get('open'))
            disarmed=bool(attempt.get('trap') and attempt.get('skill')=='demolitions'
                          and not attempt.get('refused')
                          and ((target is None and now-attempt['since']>=1.0)
                               or (target is not None and not target.get('trap'))))
            holds=bool(attempt.get('container')) and not attempt.get('refused')
            taken=self._take_for_partner(attempt,target) if holds else None
            holds=holds and bool(attempt.get('container'))  # an engine that cannot say has just said so
            if attempt.get('refused'):
                outcome='It could not be done: '+why_not(attempt['refused'])+'.'
            elif taken is not None:
                # What the game holds in it, by the game: it went to their partner, and it is what they are told.
                partner=(context.get('leader') or {}).get('name') or 'their partner'
                outcome=('It worked: it is unlocked now. ' if unlocked else '')+loot.outcome(taken,partner)
                if loot.found(taken):
                    self._tell(loot.notice(self.profile.snapshot()['name'],taken,attempt['name']))
            elif (unlocked or opened) and holds and not late:
                return  # a container: what is in it is still to be had
            elif disarmed:
                outcome='It worked: the trap is disarmed.'
            elif unlocked:
                outcome='It worked: it is unlocked now.'
            elif opened:
                outcome='It is open now.'
            elif late:
                outcome=('It did not work: it is still locked.' if target and target.get('locked') else
                         'Nothing came of it that can be seen.')
            else:
                return  # still to be seen
            if taken is None and (holds or attempt.get('unseen')) and not outcome.startswith(('It did not','It could not')):
                outcome+=' '+loot.UNSEEN
            self.bridge.last_attempt=None
            if attempt['kind']=='use_skill' and outcome.startswith(('It worked','It is open now.')):
                self._goal_event('skill',context,now,skill=attempt.get('skill'))   # a skill of theirs worked, by the game
            how=(SKILL_NAMES.get(attempt.get('skill') or '','their skill')+' on ' if attempt['kind']=='use_skill' else 'to use ')
            line='tried '+how+attempt['name']+'. '+outcome
            try:
                self._memory().append('noted',self.profile.snapshot()['name']+' '+line,how='saw',module=context.get('module') or '')
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
            self._set(last_action='They '+line)
            step=self.step
            if (step and step.get('outcome') is None and step['intent'].get('target_id')==attempt['id']
                    and step['intent']['kind'] in ('interact','use_skill')):
                # A step of a list: what came of it is told with the rest, when the list ends. A door they went
                # to open and that stayed shut did not work, whatever else can or cannot be seen.
                worked=not (attempt.get('refused') or outcome.startswith('It did not work')
                            or (attempt['kind']=='interact' and attempt.get('type')=='door' and outcome.startswith('Nothing came')))
                step['outcome']=(worked,line.rstrip('.'))
            else:
                told=self.attempt_line='You '+line
                if (not self.plan and self.step is None and not self.task
                        and not getattr(self,'explicit_wait',False) and self.intent['kind'] not in ('follow','wait')):
                    self.intent=dict(kind='follow',target_id=None,skill=None)
        if told and self.state['mode']=='player2' and not self.pending and not self.unanswered:
            self.attempt_line=None
            self.attempt_of_list=False
            asks,self.attempt_suffix=self.attempt_suffix,None
            self._chat('[What happened, as it really was, not a new command from your partner] '+told+
                       (asks or ' Tell your partner what happened in a few words, as it was. Do not try again unless they ask.'))
        elif told and self.state['mode']!='player2':
            self._untold()

    def _take_for_partner(self,attempt,target):
        """They are at a container they went to open. What the game gave their partner from it, or None while that
        cannot be had (they are still on their way, it has not opened, the player has a container screen up). An
        engine that cannot say at all leaves the attempt as it always was, marked as one whose contents nobody saw."""
        take=getattr(self.bridge,'take_for_player',None)
        if take is None or not target or (target.get('dist') if target.get('dist') is not None else 99)>loot.REACH:
            return None
        try:
            taken=take(attempt['id'])
        except ValueError:
            return None
        if taken is None:
            attempt['container'],attempt['unseen']=False,True
        return taken

    # Several actions in one reply

    @staticmethod
    def _here(context):
        """Whether they are there to act and to be judged. During a scene or a conversation the game takes their
        body out of the world for a moment and nothing is listed around them (seen in a hidden game: an attempt
        was then told as "nothing came of it" and a step as "lost sight of it")."""
        return bool(context.get('connected') and context.get('actions_allowed',True))

    def _in_fight(self,context):
        """A fight is going on around them. The game itself sends their character into it (an idle co-op character
        joins a fight it stands in: seen in a hidden game, 2026-11-13, joined in four seconds with nothing sent),
        so nothing else is asked of their body until it is over."""
        return bool(context.get('fighting'))

    def _hold(self,context,now):
        """While they are not there, nothing they began is judged and the wait is not counted against it."""
        if self._here(context):
            self.held_at=None
            return
        if self.held_at is not None:
            for clock in (self.step,getattr(self.bridge,'last_attempt',None)):
                if clock and 'since' in clock:
                    clock['since']+=now-self.held_at
        self.held_at=now

    def _step_words(self,intent,context=None):
        """A step in plain words, for what they are told of it and what the panel shows."""
        context=context if context is not None else self.state['context']
        nearby=context.get('nearby') or []
        target=next((x for x in nearby if x.get('id')==intent.get('target_id')),None) or {}
        name=target.get('name') or target.get('tag')
        if not name:   # someone travelling with them, out of sight for the moment
            leader=context.get('leader') or {}
            name=(leader.get('name') if leader.get('id') is not None and leader.get('id')==intent.get('target_id') else
                  next((n for n,i in (context.get('travellers') or {}).items() if i==intent.get('target_id')),None))
        name=name or 'it'
        kind=intent['kind']
        if kind=='gift':
            return 'hand '+self._carried_name(intent.get('skill'))+' to '+(name if name!='it' else 'them')
        if kind=='duel':
            return 'square up to '+(name if name!='it' else 'them')
        if kind=='pazaak':
            return 'sit down to pazaak with '+(name if name!='it' else 'them')
        if kind=='follow':
            return 'take up following again'
        if kind=='wait':
            return 'stay put'
        if kind=='approach':
            return 'go over to '+name
        if kind=='use_skill':
            return 'try '+SKILL_NAMES.get(intent.get('skill') or '','a skill')+' on '+name
        if kind=='use_item':
            return 'use '+self._carried_name(intent.get('skill'))+(' on '+name if intent.get('target_id') and name!='it' else '')
        if kind=='use_power':
            return 'use '+str(intent.get('skill') or 'the Force')+(' on '+name if intent.get('target_id') and name!='it' else '')
        if kind=='stealth':
            return 'cloak in stealth' if stealth.normalize_mode(intent.get('skill'))!='off' else 'come out of stealth'
        if kind=='upgrade':
            return 'upgrade gear at '+(name if name!='it' else 'the workbench')
        if kind=='shop':
            return 'trade with '+(name if name!='it' else 'the merchant')
        if kind=='hand_back':
            return 'hand '+self._carried_name(intent.get('skill'))+' back'
        return 'use '+name

    def _plan_thing(self,intent,context):
        """The thing a step is about: as they see it around them, or, once it has slipped out of that (someone
        walking at the edge of it), as the game still lists it. None when it is gone."""
        seen=next((x for x in context.get('nearby') or [] if x.get('id')==intent.get('target_id')),None)
        where=getattr(self.bridge,'where',None)
        return seen or (where(intent.get('target_id')) if where and intent.get('target_id') else None)

    def _plan_step(self,intent,context,now):
        target=self._plan_thing(intent,context) or {}
        own=(context.get('own') or {}).get('pos')
        far=target.get('dist')
        if far is None and own and target.get('pos'):
            far=math.dist(own[:2],target['pos'][:2])
        return dict(intent=dict(intent),since=now,words=self._step_words(intent,context),outcome=None,finished=None,
                    name=target.get('name') or target.get('tag') or 'it',far=far or 0)

    def _plan_begin(self,intent,then,now):
        """A reply carried more than one action. The first has just been sent to the game; the rest wait their turn."""
        context=self.state['context']
        self.plan=[dict(step) for step in then]
        self.plan_done=[]
        self.step=self._plan_step(intent,context,now)
        return ' Then: '+'; then '.join(self._step_words(step,context) for step in self.plan)+'.' if self.plan else ''

    def _plan_drop(self):
        self.plan,self.plan_done,self.step=[],[],None

    def _untold(self):
        """What was waiting to be told them of a list that is now beside the point is not told. (Seen in a hidden
        game: told to stop, they were then asked for the next steps of the job they had just given up, and went
        on with it.)"""
        self.attempt_line,self.attempt_suffix,self.attempt_of_list=None,None,False

    def _step_state(self,step,context,now):
        """Where the step being carried out stands, by what the game shows: ('running', ''), or ('done' or
        'failed', what came of it in words)."""
        intent=step['intent']
        kind,name=intent['kind'],step['name']
        if kind=='follow':
            return 'done','took up following again'
        if kind=='wait':
            return 'done','stayed put'
        if kind=='hand_back':
            return 'done','handed '+self._carried_name(intent.get('skill'))+' back'
        if kind=='stealth':
            want_on=stealth.normalize_mode(intent.get('skill'))!='off'
            if now-step['since']<stealth.STEP_SECONDS:
                return 'running',''
            own=context.get('own_sheet')
            if isinstance(own,dict) and 'stealthed' in own and bool(own.get('stealthed'))!=want_on:
                try:
                    fresh=self.bridge.sheet()
                    if isinstance(fresh,dict):
                        self.bridge.own_sheet=context['own_sheet']=own=fresh
                except Exception:
                    pass
            if isinstance(own,dict) and 'stealthed' in own and bool(own.get('stealthed'))!=want_on:
                if now-step['since']<stealth.SETTLE_TIMEOUT:
                    return 'running',''
                return 'failed','could not enter stealth' if want_on else 'could not leave stealth'
            return 'done',('cloaked in stealth' if want_on else 'came out of stealth')
        if kind=='upgrade':
            if step.get('outcome') is not None:
                worked,line=step['outcome']
                return ('done' if worked else 'failed'),line
            if now-step['since']>bench.STEP_TIMEOUT+step['far']:
                return 'failed','could not finish at the workbench in time'
            return 'running',''
        if kind=='shop':
            if step.get('outcome') is not None:
                worked,line=step['outcome']
                return ('done' if worked else 'failed'),line
            if now-step['since']>trade.STEP_TIMEOUT+step['far']:
                return 'failed','could not finish trading in time'
            return 'running',''
        if kind in ('use_item','use_power'):
            if now-step['since']<prep.STEP_SECONDS:
                return 'running',''
            used=self._carried_name(intent.get('skill')) if kind=='use_item' else str(intent.get('skill') or 'the Force')
            on=''
            if intent.get('target_id'):
                leader=context.get('leader') or {}
                who=(leader.get('name') if leader.get('id')==intent.get('target_id') else
                     next((n for n,i in (context.get('travellers') or {}).items() if i==intent.get('target_id')),None))
                on=' on '+(who or name) if (who or name)!='it' else ''
            return 'done','used '+used+on
        target=self._plan_thing(intent,context)
        own=(context.get('own') or {}).get('pos')
        reach=PLAN_REACH_SOMEONE if (target or {}).get('type','creature')=='creature' else PLAN_REACH
        near=bool(target and own and target.get('pos') and math.dist(own[:2],target['pos'][:2])<=reach)
        late=now-step['since']>PLAN_STEP_SECONDS+step['far']
        if kind=='approach':
            if near:
                return 'done','went over to '+name
            if target is None:
                return 'failed','lost sight of '+name+' on the way'
            return ('failed','did not reach '+name) if late else ('running','')
        if step.get('outcome'):  # the game's own answer to an attempt, as _watch_attempt read it
            worked,line=step['outcome']
            return ('done' if worked else 'failed'),line
        attempt=getattr(self.bridge,'last_attempt',None)
        mine=attempt if attempt and attempt.get('id')==intent['target_id'] else None
        if (kind=='interact' and near and (target or {}).get('type')!='door' and now-step['since']>=3
                and not (attempt and attempt.get('refused')) and not (mine and mine.get('container'))):
            # They reached the thing and used it. (A container is waited for: what the game holds in it is what
            # came of using it, and _watch_attempt reads that.)
            if mine:
                self.bridge.last_attempt=None
            return 'done','used '+name+(', and did not see what, if anything, was in it' if mine and mine.get('unseen') else '')
        if now-step['since']>PLAN_STEP_SECONDS+step['far']+6:
            return 'failed','could not '+step['words']+': nothing came of it'
        return 'running',''

    def _plan_tick(self,context,now):
        """Carry a list of actions forward: the next step when the one before is done, and at the end, or as soon
        as a step fails, one stage direction that tells them what happened."""
        step=self.step
        if not step or not self._here(context):
            return
        if step['finished'] is None and self._in_fight(context):
            if getattr(self.bridge,'last_attempt',None):
                self.bridge.last_attempt=None  # what they had their hand on is not reported a second time, as a failed try
            self._plan_end(context,'broke off because a fight began')
            return
        if step['finished'] is None:
            state,said=self._step_state(step,context,now)
            if state=='running':
                return
            step['finished']=(state,said)
        state,said=step['finished']
        if state!='done' and getattr(self,'area_sweep_active',False):
            tid=(step.get('intent') or {}).get('target_id')
            if tid is not None:
                if getattr(self,'area_sweep_ids',None) is None:
                    self.area_sweep_ids=set()
                self.area_sweep_ids.add(tid)
        if (state=='done' or getattr(self,'area_sweep_active',False)) and self.plan:
            self.plan_done.append(said)
            following=self.plan.pop(0)
            words=self._step_words(following,context)
            try:
                self._hold_reflex_for(following)
                action=self.bridge.intent(following)
            except ValueError as error:
                self.plan.insert(0,following)
                self._plan_end(context,'could not '+words+': '+why_not(str(error)[:120]))
                return
            if following['kind']=='hand_back':
                self._handed_back(following.get('skill'))
            if following['kind']=='wait':
                self.explicit_wait=True
            elif following['kind']=='follow':
                self.explicit_wait=False
            self.intent=following
            self.step=self._plan_step(following,context,time.monotonic())  # from when the game had it, not from before it was asked
            self._set(last_action='Next: '+words+'. '+action)
            return
        if state=='done':
            self.plan_done.append(said)
            self._plan_end(context,None)
        else:
            self._plan_end(context,said)

    def _plan_end(self,context,failure):
        """The list is over. They are told once, as the game showed it: what they did, and if a step failed, that
        and what was left undone because of it."""
        left=[self._step_words(step,context) for step in self.plan]
        done=list(self.plan_done)
        self._plan_drop()
        told='You '+'. Then you '.join(done+([failure] if failure else []))+'.'
        if failure and left:
            told+=' So you left the rest undone: '+'; then '.join(left)+'.'
        asks=None
        if self.task:
            goal=self.task['goal']
            more_sweep=bool(
                getattr(self,'area_sweep_active',False)
                and unchecked_unlocked_containers(context.get('nearby'),exclude_ids=getattr(self,'area_sweep_ids',()))
                and self.profile.task_round(done)<TASK_ROUNDS
            )
            if failure and not more_sweep:
                self._task_end('a step failed')
                self.area_sweep_active=False
                told+=' That ends the job you had taken on ("'+goal+'").'
            elif getattr(self,'area_sweep_active',False) and not unchecked_unlocked_containers(context.get('nearby'),exclude_ids=getattr(self,'area_sweep_ids',())):
                self._task_end('all unlocked containers here were checked')
                self.area_sweep_active=False
                told+=' That checks all the unlocked containers around here, ending your job ("'+goal+'").'
            elif self.profile.task_round(done)>=TASK_ROUNDS:
                self._task_end('it had gone on long enough')
                told+=' You have been at your job ("'+goal+'") a good while now: leave it there.'
            else:
                told+=(' '+TASK_MARK+' "'+goal+'". If there is more to do toward it, set the next steps now and give "task" '
                       'again; if it is done, or cannot be done, say so and give "task": null.')
                asks=' Tell your partner in a few words how it stands.'
        if failure:
            try:
                self._memory().append('noted',self.profile.snapshot()['name']+' '+failure+'.'+
                                      (' Left undone: '+'; then '.join(left)+'.' if left else ''),how='saw',
                                      module=context.get('module') or '')
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
        self._set(last_action=('They '+failure+'.'+(' Left undone: '+'; then '.join(left)+'.' if left else '')) if failure
                  else 'They did what they set out to do: '+'; then '.join(done)+'.')
        if not self.task and not getattr(self,'explicit_wait',False) and self.intent['kind'] not in ('follow','wait'):
            self.intent=dict(kind='follow',target_id=None,skill=None)
        self.attempt_line=told  # put to them by _watch_attempt as soon as they are free to answer
        self.attempt_suffix=asks
        self.attempt_of_list=True

    # A job they have taken on

    def _task_end(self,why):
        """Their job is over. It goes into their record with how it ended."""
        task=self.profile.end_task()
        self.task=None
        if self.attempt_suffix:
            self._untold()  # they were about to be asked for its next steps: there are none to ask for now
        if not task:
            return
        self._tell(talking.job_notice(self.profile.snapshot()['name'],task['goal'],why))
        try:
            self._memory().append('noted',self.profile.snapshot()['name']+' had taken on a job ("'+task['goal']+'"). It ended: '+why+'.',
                                  how='saw',module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _promise_after(self,intent,task,promised,settled):
        """What a reply does to their word (promise.py): one they had given is settled as the model says, where code
        can see it is so (doing it needs an action or a job set in this answer); one this reply gives that nothing in
        it carries out is kept, to be put in front of them until it is settled."""
        profile=self.profile.snapshot()
        name,played=profile.get('name') or '',float(profile.get('played') or 0)
        held=promises.clean(profile.get('promise'))
        acting=intent['kind']!='keep' or bool(task)
        if held:
            if settled=='taking_it_back':
                self._promise_end(promises.taken_back_words(name,held['what']),'said')
                held=None
            elif settled=='doing_it' and acting:
                self._promise_end(promises.kept_words(name,held['what']),'lived')
                held=None
        if not promised or promises.carried(promised,intent['kind']!='keep',task):
            return
        if held and held['what']!=promised['what']:
            self._promise_end(promises.not_kept_words(name,held['what']),'saw')   # a newer word takes its place
        self.profile.set_promise(dict(promised,said=played,module=self.state['context'].get('module') or ''))

    def _promise_end(self,words,how):
        self.profile.set_promise(None)
        try:
            self._memory().append('noted',words,how=how,module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _maybe_promise_lapse(self,now):
        """A promise neither kept nor taken back for LAPSE_SECONDS of play was not kept: it goes into their record
        so, and is let go. Looked at every half minute."""
        if now-getattr(self,'promise_looked',float('-inf'))<30:
            return
        self.promise_looked=now
        profile=self.profile.snapshot()
        held=promises.clean(profile.get('promise'))
        if held and float(profile.get('played') or 0)-held['said']>=promises.LAPSE_SECONDS:
            self._promise_end(promises.not_kept_words(profile.get('name') or '',held['what']),'saw')

    def _task_after(self,message,intent,task,read):
        """What a reply does to the job they are on. task: the goal the reply gave, or None. Returns whether they
        are on a job now. Whether a line told them to stop is not read from its words: the reply says so by giving
        no task, and code takes that as an end only where it can be one."""
        own_line=not message.startswith('[')
        round_reply=message.startswith('[What happened') and TASK_MARK in message
        if self.task:
            if round_reply and (task is None or intent['kind']=='keep'):
                # Told how their last steps went, they gave the job up or set no further step toward it.
                self._task_end('they said it was done' if task is None else 'they set no further step')
                self.area_sweep_active=False
                if intent['kind']=='keep' and not getattr(self,'explicit_wait',False) and self.intent['kind'] not in ('follow','wait'):
                    self.intent=dict(kind='follow',target_id=None,skill=None)
                return False
            if task and (not own_line or intent['kind']=='keep' or task==self.task['goal']):
                return True   # still on it
            if task is None and not (own_line and (intent['kind']!='keep' or read=='direct')):
                return True   # plain talk, or something the world told them: the job stands
            self._task_end('their partner gave a new order' if intent['kind'] not in ('keep','wait') else 'their partner had them stop')
        if task and own_line and intent['kind'] in SAFE_KINDS+('keep',) and self.bridge.guest:
            self.task=self.profile.begin_task(task,self.state['context'].get('module') or '')
            self._tell(talking.job_notice(self.profile.snapshot()['name'],self.task['goal']))
            try:
                self._memory().append('noted',self.profile.snapshot()['name']+' took on a job: "'+self.task['goal']+'".',how='saw',
                                      module=self.state['context'].get('module') or '')
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
            if intent['kind']=='keep':
                # They said yes and named the job, and set no step (seen on the free model: "I'll keep moving
                # between the footlocker and Trask", with nothing to carry out). They are asked for the first ones.
                # (Asked so, the free model once more said it was starting and set nothing; so the asking now says
                # what a step is. That wording has not been seen to work.)
                self.attempt_line=('You have taken on a job and not yet begun it. '+TASK_MARK+' "'+self.task['goal']+'". Set its '
                                   'first steps now: an intent other than keep, on something listed under "nearby", with '
                                   'what follows it under "then"; and give "task" again. If you will not do it after all, '
                                   'say so and give "task": null.')
                self.attempt_suffix=' Tell your partner in a few words what you are starting with.'
                self.attempt_of_list=True
            return True
        return False

    # Build: who they already were when the journey began

    def _starting_choice(self,options):
        """Their skills and first feat at creation: their own choice, when Player2 plays them and
        level-ups are theirs. None leaves it to their skill priorities (engine.starting_choice)."""
        profile=self.profile.snapshot()
        if (self.state['mode']!='player2' or not profile['game_client_id'] or not profile.get('sheet')
                or profile.get('level_ups','companion')!='companion'):
            return None
        return self.client_factory(profile['game_client_id']).choose_level(profile,options,(),(),start=True)

    def _note_start(self,existed):
        """Once, when their body is first made: what they came into the journey able to do goes into their record."""
        actual=self.profile.snapshot()['actual_build'] or {}
        if existed or not actual.get('starting'):
            return
        why=actual.get('starting_why') or ''
        try:
            name=self.profile.snapshot()['name']
            self._memory().append('level',name+' came into this journey already able. '+actual['starting']+
                                  (' In their words: "'+why+'"' if why else ''),how='said' if why else 'saw',module='')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        self._set(last_action=self.state['last_action']+' They start with: '+actual['starting'].partition(': ')[2])

    # Build: who chooses at a new level

    def _maybe_level(self,context,now):
        """A level is waiting. If the choice is the companion's, they make it: as themselves with
        Player2, or the game's Recommended picks without it. Tried at most every twenty seconds."""
        if (not context.get('level_up_available') or self.pending or self.unanswered or self.state['mode']=='off'
            or self.step is not None or self.plan or getattr(self,'attempt_line',None) or getattr(self.bridge,'last_attempt',None)
            or now-self.last_level_try<(LEVEL_RETRY_SECONDS if self.level_decided else 20)):
            return
        self.last_level_try=now
        profile=self.profile.snapshot()
        own=self.state['context'].get('own_sheet')
        jstate=jedi.clean_state(profile.get('jedi'))
        if jedi.companion_has_jedi_class(own) and jstate['status']!='jedi':
            jstate['status']='jedi'
            self.profile.set_jedi_state(jstate)
        want_jedi=jstate['status']=='unlocked' and not jedi.companion_has_jedi_class(own)
        jedi_cls=jstate['chosen_class'] if want_jedi and jstate['chosen_class'] in jedi.JEDI_BASE_CLASSES else None
        if want_jedi and jedi_cls is None:
            companion_picks=(profile.get('level_ups','companion')=='companion'
                             or jstate.get('class_chosen_by')=='companion')
            if not companion_picks:
                # Wait for the player to pick their Jedi class (on the conversation screen or panel)
                jedi_cls=jedi.JEDI_SENTINEL
            else:
                if self.state['mode']=='player2' and profile['game_client_id'] and profile.get('sheet'):
                    client=self.client_factory(profile['game_client_id'])
                    if hasattr(client,'choose_jedi_class'):
                        align=self._own_alignment()
                        future=self.executor.submit(lambda:client.choose_jedi_class(profile,own=own,alignment=align))
                        self.pending=(future,self.epoch,('jedi_class',None))
                        self.last_think=now
                        self._set(busy=True,error='',last_action='They are choosing which Jedi path to walk.')
                        return
                jedi_cls=jedi.fallback_jedi_class(own)
                jstate['chosen_class']=jedi_cls
                self.profile.set_jedi_state(jstate)
        options=self._with_arms(self.bridge.level_options(class_id=jedi_cls) if jedi_cls is not None else self.bridge.level_options())
        if not options:
            return
        if options.get('level')==getattr(self,'level_done',None):
            return  # the level they just took: the game has not caught up yet
        decided=self.level_decided
        if decided and (decided[0]!=profile['name'] or decided[1]!=options.get('level')
                        or profile.get('level_ups','companion')!='companion'):
            self.level_decided=decided=None  # it was for another level or another person, or the player now decides
        if decided:
            self._take_level(decided[4] if len(decided)>4 and decided[4] else options,decided[2],decided[3])  # already decided: taken now, and not asked again
            return
        if profile.get('level_ups','companion')!='companion':
            # The player's call: the panel shows the choices and sends them back.
            if self.state.get('level_options')!=options:
                self._set(level_options=options,last_action='They have a level waiting for you to choose. '
                          'The choices are in the panel under "Their build".')
            return
        if self.state['mode']=='player2' and profile['game_client_id'] and profile.get('sheet'):
            recent=[]
            try:
                recent=[e['text'] for e in reversed(self._memory().select(
                    kinds=('fight','fell','arrival','opinion','conversation','level'),limit=10))]
            except Exception:
                pass  # a memory fault does not stop them levelling
            client=self.client_factory(profile['game_client_id'])
            gear=self.state.get('gear') or None

            def choose():
                asked=self._noted_for(client,profile,LEVEL_SITUATION)
                if own:
                    return client.choose_level(profile,options,recent,asked,own=own,gear=gear)
                return client.choose_level(profile,options,recent,asked)
            future=self.executor.submit(choose)
            self.pending=(future,self.epoch,('level',options))
            self.last_think=now
            self._set(busy=True,error='',last_action='They have grown and are deciding what to get better at.')
        else:
            self._take_level(options,None,'')

    def _noted_for(self,client,profile,situation):
        """What bears on a choice nobody prompted (night-run queue item 4): memories found by relevance to its
        situation, by meaning where Player2 is there and by words where not, and the newest of their own notes. Off
        the game loop. A memory fault leaves the newest notes alone."""
        newest=list(profile.get('memories') or [])[-NOTES_NEWEST:]
        mode=profile.get('long_memory','full')
        if mode=='off':
            return list(profile.get('memories') or [])[-8:]
        try:
            record=self._memory()
            now=record.last_played or 0
            try:
                got=remember_for(record,situation,now,mode=mode,embed=client.embed if mode=='full' else None,
                                 model=EMBED_MODEL,index=self.vector_index)
            except (Player2Error,AttributeError):
                got=remember_for(record,situation,now,mode='keyword' if mode=='full' else mode)
            found=list(got.get('recalled') or [])[:SITUATION_MOST]
        except Exception:
            found=[]
        return found+[m for m in newest if not any(m in f for f in found)]

    def _arms_facts(self):
        read=getattr(self.bridge,'fight_facts',None)
        try:
            return read() if read is not None else None
        except Exception:
            return None

    def _with_arms(self,options):
        """The level's choices with what each feat is for, by the game's own tables and what they hold and carry
        (arms.py): notes for them to read, and the feats for a weapon they do not have, which are not taken."""
        facts=self._arms_facts() if options else None
        if not facts:
            return options
        own,gear=self.state['context'].get('own_sheet'),self.state.get('gear') or {}
        way=(self.profile.snapshot().get('discipline') or {}).get('arms')
        notes,wasted=arms.feat_notes(options,facts,own,gear,way)
        used=[]
        try:
            used=[(e.get('source') or {}).get('named') or e['text'] for e in self._memory().select(kinds=('noted',),limit=40)
                  if e['text'].startswith('In that fight')][:3][::-1]
        except Exception:
            pass
        prefer=arms.preferred(options,facts,own,gear,way)
        due=arms.behind(options,facts,own,gear,way)
        if due:
            # Behind in how they fight: this level's feat is chosen among those that are for it.
            wasted|={c['id'] for c in options['feats']['candidates'] if c['id'] not in prefer}
        said,closed=arms.ability_notes(facts,gear)
        return dict(options,notes=notes,wasted=sorted(wasted),prefer=prefer,ability_notes=said,ability_barred=sorted(closed),
                    fight_now=disciplines.rule(self.profile.snapshot().get('discipline'),self._own_alignment())+'\n'+arms.fight_now(facts,own,gear,used,due=due))

    def _take_level(self,options,picked,note):
        choice,summary=legal_level_choice(options,picked)
        accepted,reason=self.bridge.take_level(choice)
        if not accepted and ('no level-up allowed' in reason or reason.replace(' ','_') in LEVEL_NOT_NOW):
            # The game is not letting a level be taken at this moment (a conversation or a fight on the host's
            # side), or this level is no longer waiting. Nothing went wrong. What they decided is kept and is
            # taken, without asking them again, when the game next offers this same level.
            self.level_decided=(self.profile.snapshot()['name'],options['level'],picked,note,options)
            self._set(level_options=None,error='',last_action='They have decided what to take at their new level and will take '
                      'it as soon as the game allows (not during a conversation or a fight).')
            return
        self.level_decided=None
        if not accepted and choice!=options['recommended']:
            # The host is the judge. If it refuses their picks, the game's own are offered instead.
            note=' The host refused their own picks ('+reason+'), so they took the recommended ones.'
            choice,summary=legal_level_choice(options,None)
            accepted,reason=self.bridge.take_level(options['recommended'])
        if not accepted:
            self._set(last_action='The host refused the level-up ('+reason+').')
            return
        self._set(level_options=None)
        self.level_done=options['level']
        self.last_level_try=float('-inf')  # another level may be waiting behind this one
        if options.get('class') in jedi.JEDI_BASE_CLASSES:
            jnow=jedi.clean_state(self.profile.snapshot().get('jedi'))
            if jnow['status']!='jedi':
                jnow['status']='jedi'
                self.profile.set_jedi_state(jnow)
                if jnow.get('adopt_lightsaber',True) and (self.profile.snapshot().get('discipline') or {}).get('arms')!='lightsaber':
                    self.profile.set_discipline(dict(
                        arms='lightsaber',
                        why=jnow.get('chosen_why') or 'Now trained in the Force, a lightsaber is their weapon.',
                        chosen_by='them'))
                self.gear_considered=None
                self.style_seen=None
                try:
                    fresh=self.bridge.sheet()
                    if isinstance(fresh,dict):
                        self.bridge.own_sheet=fresh
                        if isinstance(self.state.get('context'),dict):
                            self.state['context']['own_sheet']=fresh
                except Exception:
                    pass
        line=level_line(summary)
        why=picked.get('why','').strip() if isinstance(picked,dict) and summary['theirs'] else ''
        if not summary['theirs'] and not note:
            note=' These are the game\'s recommended picks.'
        try:
            name=self.profile.snapshot()['name']
            self._memory().append('level',name+' chose at a new level. '+line+(' Their reason: "'+why+'"' if why else ''),
                                  how='said' if why else 'saw',module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        self._set(error='',last_action=line+note)
        if why and self.bridge.guest:
            self._say(why)

    # Build: who chooses what they wear

    def _maybe_gear(self,now):
        """Keep the panel's view of their equipment current and, when what they could wear has
        changed and the choice is theirs, let them make it."""
        tick=getattr(self.bridge,'gear_tick',None)
        if tick is None:
            return
        if tick!=self.gear_tick_seen:
            seen=self.bridge.gear()
            if seen is False:
                return  # their body is away for a moment; ask again on the next look
            self.gear_tick_seen=tick
            self._set(gear=seen)
        if now-self.last_bag>5:
            self.last_bag=now
            self._set(host_items=self.bridge.host_items())
        gear=self.state.get('gear')
        if not gear:
            return
        self._never_empty_handed(gear,now)
        stamp=self._gear_stamp(gear)
        if stamp==self.gear_considered and not (self.gear_asked and not self.pending and not self.unanswered):
            return
        profile=self.profile.snapshot()
        if profile.get('equipment','companion')!='companion' or not (wearable(gear) or self.gear_asked):
            self.gear_considered=stamp  # the player's call, or nothing to choose from
            self.gear_asked=None
            return
        if (self.pending or self.unanswered or self.state['mode']=='off' or not self.state['context'].get('actions_allowed') or
            not self.state['context'].get('connected',True) or now-self.last_gear_try<20):
            return  # busy, or not theirs to act, or their body is away for a moment
        self.last_gear_try=now
        if self.state['mode']=='player2' and profile['game_client_id'] and profile.get('sheet'):
            recent=[]
            try:
                recent=[e['text'] for e in reversed(self._memory().select(
                    kinds=('fight','fell','arrival','opinion','noted'),limit=8))]
            except Exception:
                pass  # a memory fault does not stop them dressing
            client=self.client_factory(profile['game_client_id'])
            own=self.state['context'].get('own_sheet')
            asked=[]
            facts=self._arms_facts()
            if facts:
                gear=dict(gear,notes=arms.gear_notes(facts,own,gear))   # what each weapon is for, and their training for it
            way=disciplines.rule(profile.get('discipline'),self._own_alignment())
            if way:
                asked.append(way)
            if self.gear_asked:
                asked.append('Just now your partner said to you: "'+self.gear_asked+'"')
                self.gear_asked=None
                self.gear_look_asked=True
            def choose():
                found=self._noted_for(client,profile,GEAR_SITUATION)+asked
                if own:
                    return client.choose_gear(profile,gear,recent,found,own=own)
                return client.choose_gear(profile,gear,recent,found)
            future=self.executor.submit(choose)
            self.pending=(future,self.epoch,('gear',gear))
            self.last_think=now
            self._set(busy=True,error='',last_action='They are looking over what they carry.')
        else:
            self._take_gear(gear,None,'')

    def _never_empty_handed(self,gear,now):
        """With nothing in their main hand and a weapon of theirs in the pack, it is taken up, without waiting for
        them to look over what they carry. Seen with Player2 answering on Haiku, 2026-11-15: its look did not come
        round in time, and it fought four waves bare-handed with a pistol in its pack. A rule of the game's facts,
        not a decision: which weapon is their discipline's, or the one their training goes with."""
        if (now<getattr(self,'armed_after',0) or not self.state['context'].get('connected')
                or not self.state['context'].get('actions_allowed') or not hasattr(self.bridge,'wear')):
            return
        facts=self._arms_facts()
        if not facts:
            return
        own,way=self.state['context'].get('own_sheet'),(self.profile.snapshot().get('discipline') or {}).get('arms')
        if 4 in worn(gear):
            # Their discipline dictates what is in their hand, while what they wear is theirs to choose: a weapon of
            # another kind is changed for one of theirs from the pack. Never when the player chooses for them.
            if self.profile.snapshot().get('equipment','companion')!='companion':
                return
            armed=arms.to_discipline(facts,own,gear,way)
        else:
            armed=arms.to_hand(facts,own,gear,way)
        if not armed:
            return
        self.armed_after=now+10
        if self.bridge.wear(armed[0],4):
            name=self.profile.snapshot()['name']
            had=worn(gear).get(4)
            self._set(gear=self.bridge.gear() or gear,last_action=name+' took up '+armed[1]+'.')
            self.gear_considered=self._gear_stamp(self.state.get('gear') or gear)
            try:
                self._memory().append('noted',name+' took up '+armed[1]+('; nothing was in their hand.' if not had else
                                      ' in place of '+had.get('name','what they held')+', which is not how they fight.'),how='saw',
                                      module=self.state['context'].get('module') or '')
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])

    def _settled_gear(self,gear):
        """What they wear and carry once the game has caught up with a change. The host confirms the hand
        first and the bag a moment later; a view taken in between would look like something new and
        make them think the whole thing over again for nothing."""
        after=self.bridge.gear() or gear
        for _ in range(8):
            time.sleep(0.25)
            again=self.bridge.gear() or after
            if gear_stamp(again)==gear_stamp(after):
                return again
            after=again
        return after

    def _gear_stamp(self,gear):
        """What they could wear and do wear, and what they are trained in: new training reopens the question
        of how they are armed, as a new item does."""
        # The sheet last read from the game: a moment without their body (a door, a scene) is not new training.
        own=self.state['context'].get('own_sheet') or getattr(self.bridge,'own_sheet',None) or self.own_seen
        self.own_seen=own
        return gear_stamp(gear),trained_in(own)

    def _take_gear(self,gear,picked,note):
        # What they carry is read again before anything is put on: the look began seconds ago, and since then they
        # may have handed a thing over. Seen with Player2 answering, 2026-11-15: a pistol handed back was put on
        # again from the older view of the bag. A change for a thing no longer carried is dropped.
        now=self.bridge.gear() if hasattr(self.bridge,'gear') else None
        # Their picks are numbered by the list they were shown, so they are read against that list first.
        changes=legal_gear_changes(gear,picked) if isinstance(picked,dict) else plain_gear_changes(gear)
        if now:
            still={str(i.get('tpl') or '').lower() for i in now.get('bag') or []}
            changes=[c for c in changes if not c['tpl'] or str(c['tpl']).lower() in still]
            gear=now
        facts=self._arms_facts()
        way=(self.profile.snapshot().get('discipline') or {}).get('arms')
        if facts and way and self.profile.snapshot().get('equipment','companion')=='companion':
            # A weapon not of their discipline is not put in their hand while one of theirs is in the pack.
            kinds=arms.tables(facts)['kind']
            bag={str(i.get('tpl') or '').lower():i for i in (gear.get('bag') or [])}
            theirs=any(disciplines.fits(way,kinds.get(i.get('baseItem'))) and 4 in (i.get('slots') or []) for i in bag.values())
            if theirs:
                changes=[c for c in changes if not (c['slot']==4 and c['tpl'] and
                         not disciplines.fits(way,kinds.get((bag.get(str(c['tpl']).lower()) or {}).get('baseItem'))))]
        if facts and not any(c['slot']==4 and c['tpl'] for c in changes):
            armed=arms.to_hand(facts,self.state['context'].get('own_sheet'),gear,(self.profile.snapshot().get('discipline') or {}).get('arms'))
            if armed:
                changes=[c for c in changes if c['slot']!=4]+[dict(slot=4,tpl=armed[0],name=armed[1])]
                note+=' Nothing was in their hand, so they took up '+armed[1]+'.'
        done=[c for c in changes if self.bridge.wear(c['tpl'],c['slot'])]
        refused=[c['name'] for c in changes if c not in done]
        after=self._settled_gear(gear) if done else (self.bridge.gear() or gear)
        self._set(gear=after)
        # Their mind is made up about this arrangement; only something new reopens it.
        self.gear_considered=self._gear_stamp(after)
        why=picked.get('why','').strip() if isinstance(picked,dict) else ''
        if done:
            line=gear_line(done)
            try:
                name=self.profile.snapshot()['name']
                self._memory().append('noted',name+' changed what they wear. '+line+(' Their reason: "'+why+'"' if why else ''),
                                      how='said' if why else 'saw',module=self.state['context'].get('module') or '')
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
        else:
            line='They kept what they had on.'
        if refused:
            note+=' The host refused: '+', '.join(refused)+'.'
        self._set(error='',last_action=line+note)
        asked,self.gear_look_asked=self.gear_look_asked,False
        if asked and self.state['mode']=='player2':
            # Their partner spoke of it: what came of the look is told to them as what happened, and they say it
            # as it was (an answer given before the look may have promised what the game does not allow).
            told=looked_over(gear_line(done) if done else '',after,getattr(self,'handed_tpl',None))
            if told:
                self.attempt_line='You '+told
                self.attempt_of_list=False
        elif why and self.bridge.guest:
            self._say(why)

    def _player_equips(self,payload):
        """The player dresses the companion from the panel (equipment set to "I decide")."""
        if self.profile.snapshot().get('equipment','companion')!='player':
            raise ValueError('They choose their own equipment. Set Equipment to "I decide" to choose for them.')
        gear=self.bridge.gear() if self.bridge.guest else None
        if not gear:
            raise ValueError('Their equipment cannot be read right now.')
        if not isinstance(payload,dict) or type(payload.get('slot')) is not int:
            raise ValueError('Choose an item and where it goes.')
        if payload.get('tpl') is None:
            number=0
        else:
            number=next((n for n,item in enumerate(wearable(gear),1) if item['tpl']==payload.get('tpl')),-1)
        changes=legal_gear_changes(gear,dict(changes=[dict(slot=payload['slot'],item=number)]))
        if not changes:
            raise ValueError('The game does not allow that item there.')
        done=[c for c in changes if self.bridge.wear(c['tpl'],c['slot'])]
        after=self.bridge.gear() or gear
        self.gear_considered=self._gear_stamp(after)
        self._set(gear=after,error='',last_action=('You chose for them: '+gear_line(done)) if done else
                  'The host refused that change.')
        if done:
            try:
                name=self.profile.snapshot()['name']
                self._memory().append('noted','The player chose what '+name+' wears. '+gear_line(done),how='saw',
                                      module=self.state['context'].get('module') or '')
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])

    def _player_levels(self,payload):
        """The player makes the companion's picks from the panel (level-ups set to "I decide")."""
        if self.profile.snapshot().get('level_ups','companion')!='player':
            raise ValueError('They choose their own level-ups. Set Level-ups to "I decide" to choose for them.')
        options=self.bridge.level_options() if self.bridge.guest else None
        if not options:
            raise ValueError('No level is waiting.')
        if payload is not None and not isinstance(payload,dict):
            raise ValueError('Those are not level-up choices.')
        picked=dict(payload,why='') if payload else None
        self._take_level(options,picked,' You chose these for them.' if payload else '')

    def _create(self,choices):
        """Write the character sheet: resolve anything left to chance, then ask Player2 in the background."""
        if self.pending:
            raise ValueError('Wait for the current answer before creating a character.')
        choices=dict(choices or {})
        self.profile.choose_arms(choices.pop('arms',None))      # theirs to say once they exist, unless picked here
        past=past_companions(self.profile.path.parent)   # the last few written here: this one is to be unlike them
        seed=resolve_creation(choices,past=past)
        seed['avoid']=past
        profile=self.profile.snapshot()
        note=''
        if profile['actual_build']:
            # The body already exists in the game: its name, class and gender are fixed.
            seed.update(name=profile['name'],class_name=profile['build']['class_name'],gender=profile['build']['gender'])
            note=' They already exist in the game, so their name, class and gender were kept.'
        else:
            changes=dict(build=dict(profile['build'],class_name=seed['class_name'],gender=seed['gender']))
            if seed['name']:
                changes['name']=seed['name']
            self.profile.configure(changes)
        client=self.client_factory(profile['game_client_id'])
        future=self.executor.submit(client.create_sheet,seed)
        self.epoch+=1
        self.pending=(future,self.epoch,('create',seed,note))
        self.last_think=time.monotonic()
        self._set(busy=True,error='',last_action='Writing the character. This takes a few seconds.')

    # Making the companion on the game's own screen

    def _making_show(self,spec,rows,step):
        owner=self.bridge.player_in_play() if self.making is None else self.making['owner']
        if not owner:
            return False
        try:
            state=self.bridge.talk_open_with(owner,talking.encode(spec))
        except (ValueError,RuntimeError,AttributeError) as error:
            self._set(last_action='The screen for choosing your companion could not be opened ('+str(error)[:90]+').')
            self.making=None
            return False
        self.making=dict(step=step,picked=(self.making or {}).get('picked',{}),rows=rows,opened=state.get('opened'),owner=owner)
        return True

    def _making_turn(self,now):
        """One look at the making of a companion on the game's screen: begin it when the game is in play and there
        is nobody yet, and carry each choice forward. Nothing here is asked of a model until the last choice is made."""
        if (not self.make_in_game or self.state['mode']!='player2' or self.bridge.guest or not self.bridge.host
                or not hasattr(self.bridge,'talk_open_with') or now-self.last_making<0.5):
            return
        self.last_making=now
        if self.making is None:
            if self.pending:
                return
            if self.profile.snapshot().get('sheet'):
                # They exist already: they walk in by themselves as soon as the game is in play.
                if now-self.last_arrival>=10 and self.bridge.player_in_play():
                    self.last_arrival=now
                    self.queue.put(('connect',None))
                return
            self._making_show(*talking.creation_exchange(0),0)
            return
        if self.making['step'] is None:
            # While their character sheet is being written in the background (8-18s), if the player clicked
            # "Wait for them." or dismissed the holding screen, show a reassuring HUD notice once.
            try:
                wstate=self.bridge.talk_state()
            except Exception:
                wstate={}
            if not wstate.get('running') and not self.making.get('told_wait'):
                self.making['told_wait']=True
                self._tell('Writing your companion — they will join you in a moment.')
            return   # they are being written: _finish_creation brings them in
        state=self.bridge.talk_state()
        if state.get('opened')!=self.making['opened']:
            self.making=None
            return
        done=talking.outcome(state,self.making['rows'])
        if not done:
            if not state.get('running'):
                self.making,self.make_in_game=None,False  # closed without choosing: not asked again unbidden
            return
        if done['kind']=='leave':
            self.making,self.make_in_game=None,False
            self._set(last_action='No companion was made. Ask again when you want one.')
            return
        picked=self.making['picked']
        following=None
        if done['kind']=='choose':
            picked[done['row']['key']]=done['row']['value']
            following=talking.creation_next(self.making['step'],picked)
        if following is not None:
            self._making_show(*talking.creation_exchange(following),following)
            return
        # Everything is chosen, or the rest is left to chance: they are written, and the screen holds until then.
        try:
            self._create(talking.creation_choices(picked))
        except ValueError as error:
            self._set(error=str(error))
            self.making=None
            return
        spec,rows=talking.creation_wait()
        self._making_show(spec,rows,None)

    def _finish_creation(self,future,epoch,seed,note):
        if epoch!=self.epoch:
            self._set(last_action='Discarded a character written before the settings changed.')
            return
        made_in_game,self.making=self.making is not None,None
        if made_in_game and hasattr(self.bridge,'talk_close'):
            self.bridge.talk_close()           # the screen is let go whether or not they could be written
        sheet=future.result()
        if not note:
            self._retire_memory()  # a new person, so a new record; the old one is kept on disk
        profile=self.profile.set_sheet(sheet,sensitive=self.life_roll,rng=self.jedi_rng)
        if not note:
            self._sync_host_journey_mark(only_if_marked=True)
        remember_past(self.profile.path.parent,profile['sheet'],seed.get('sparks'))   # so the next one is made unlike them
        self.life_first=None  # a new person: nothing has been asked of their life
        self.task=None        # and they have no job in hand
        self._plan_drop()
        chosen=seed.get('temperament')
        if chosen:
            # The player's pick at creation. It is theirs from the start, so they are never asked which they are.
            self.profile.set_nature(dict(temperament=chosen,why=''))
            note=' Their temperament is the one you chose: '+chosen.replace('_','-')+'.'+note
        self.epoch+=1
        self._set(error='',last_action=profile['name']+' has been written: a '+seed['gender']+' '+seed['class_name']+
                  ' from '+profile['sheet']['identity']['homeworld']+'.'+note)
        if made_in_game:
            self._tell(f"{profile['name']} ({seed['class_name'].title()} from {profile['sheet']['identity']['homeworld']}) is joining you.")
            self.last_arrival=float('-inf')    # and they walk in (_making_turn)

    def _maybe_notice(self,context,now):
        """Tell the player, in the game's own notice, when something between the two has changed: trust, regard,
        what is owed, a score held (the forces must show in the game). Held while a menu or a conversation is up,
        and while the last notice is still showing; what changed meanwhile is then told in one."""
        show=getattr(self.bridge,'hint',None)
        if show is None or self.state['mode']=='off':
            return
        profile=self.profile.snapshot()
        seen=self._bond_now(profile)
        if self.bond_shown is None or not profile.get('notices',True) or type(seen['trust']) is not int or type(seen['regard']) is not int:
            self.bond_shown,self.to_tell=seen,[]    # nothing is told of what changed while notices were off
            return
        if not context.get('actions_allowed') or now<self.notice_after:
            return
        if seen!=self.bond_shown:
            self.to_tell=(self.to_tell+talking.notice(profile['name'],self.bond_shown,seen))[-NOTICES_KEPT:]
            self.bond_shown=seen
        if self.to_tell and show(self.to_tell.pop(0),NOTICE_SECONDS):
            self.notice_after=now+NOTICE_SECONDS

    @staticmethod
    def _bond_now(profile):
        """How things stand between the two, as the player is told of changes in it."""
        bond=profile.get('bond') or {}
        return dict(trust=bond.get('trust'),regard=bond.get('regard'),balance=debt(bond)['balance'],
                    scores=sum(1 for s in bond.get('scores') or [] if isinstance(s,dict) and not s.get('settled')))

    def _tell(self,text):
        """A notice for the player's screen, shown when its turn comes (_maybe_notice)."""
        self.to_tell=(self.to_tell+[text])[-NOTICES_KEPT:]

    def _maybe_hint(self,context,now):
        """Show the player once, as the game's own notice, how to talk to them (the owner, 2026-11-14: "I don't
        actually know how to open a conversation with this npc"). The game says it, not the companion."""
        if self.hinted or self.state['mode']=='off' or not context.get('connected') or not context.get('actions_allowed'):
            return
        name=self.profile.snapshot().get('name')
        show=getattr(self.bridge,'hint',None)
        if not name or show is None:
            return
        self.hinted=True    # once, whether or not this engine could show it
        if show(talking.how_to_talk(name),14):
            self.notice_after=now+14
            self._set(last_action='Showed the player how to talk to them.')

    def _maybe_introduce(self,context,now):
        """Development behaviour: they introduce themselves as soon as they stand beside the player.
        (The shipped game will hold this until the Taris hideout.) Paced like any unprompted speech,
        so a failing backend is not asked again every second."""
        if (self.state['mode']!='player2' or self.pending or not context.get('connected') or
            not context.get('actions_allowed') or now-self.last_think<30):
            return
        profile=self.profile.snapshot()
        if profile.get('sheet') and not profile.get('introduced'):
            self._chat(INTRODUCTION)

    def _maybe_thinking_notice(self, now):
        """Show a short HUD hint once if an interactive reply waits longer than THINKING_NOTICE_SECONDS."""
        if not self.pending or self.pending[0].done() or self._thinking_noticed:
            return
        message = self.pending[2]
        if not isinstance(message, str) or message.startswith('['):
            return
        if self.state.get('mode') != 'player2' or not self.state.get('connected'):
            return
        if now - self.last_think < THINKING_NOTICE_SECONDS:
            return
        self._thinking_noticed = True
        show = getattr(self.bridge, 'hint', None)
        if show is not None:
            name = (self.profile.snapshot().get('name') or 'Your companion').strip() or 'Your companion'
            try:
                show(f'{name} is thinking...', 4)
            except Exception:
                pass

    @staticmethod
    def _clamp_inner(before,inner,*,read=None,claimed=False):
        if not isinstance(inner,dict):
            return inner
        mood=(before.get('inner'),before.get('nature'),before.get('played'))
        still=lingering(*mood)
        happy=glad(*mood) if not still else None
        if (still and (inner.get('landed') in ('stung','uneasy') or inner.get('trust')=='less')
                and inner.get('believed')!='no'              # a lie they catch is a new thing, and is counted
                and depth_of(inner)<=still['depth']          # the old hurt speaking cannot go deeper than the old hurt did
                and read!='pressure'):
            # They were already sore when this line reached them, and the line was not read as an attack. The sting
            # they report, and any trust they say it cost, is the old hurt speaking: it is kept as carried, it costs
            # the player nothing more, and it does not start the hurt over again.
            return dict(inner,carried=True,**(dict(landed='unmoved') if inner.get('landed') in ('stung','uneasy') else {}),
                        **(dict(trust='same') if inner.get('trust')=='less' else {}))
        if (happy and (inner.get('landed') in ('warmed','pleased') or inner.get('trust')=='more')
                and not inner.get('owns_up')                 # owning up to a lie is a new thing, and is counted
                and depth_of(inner)<=happy['depth']          # the good mood speaking cannot go deeper than what began it
                and read not in ('social','offer')):         # thanks, a joke, a gift, a promise: a kindness of its own
            # They were already in a good mood when this line reached them, and the line was not read as a kindness.
            # The pleasure they report, and any trust they say it earned, is the mood speaking: it is kept as carried,
            # it earns the player nothing, and it does not start the good mood over again.
            return dict(inner,carried=True,**(dict(landed='unmoved') if inner.get('landed') in ('warmed','pleased') else {}),
                        **(dict(trust='same') if inner.get('trust')=='more' else {}))
        if (not still and read in ('ask','social') and not claimed
                and inner.get('landed')=='uneasy' and depth_of(inner)<=1 and inner.get('believed')!='no'):
            return dict(inner,landed='unmoved',depth=0)
        return inner

    def _post_turn_client(self,profile):
        if self.state.get('mode')!='player2' or not profile.get('game_client_id'):
            return None
        try:
            client=self.client_factory(profile['game_client_id'])
        except Exception:
            return None
        return client if hasattr(client,'post_turn') else None

    def _schedule_post_turn(self,client,before,message,reply,intent,at_played):
        recent=list((before.get('history') or ())[-4:])
        try:
            future=self.life_executor.submit(client.post_turn,before,message,reply,recent=recent)
        except RuntimeError:
            return
        self.post_turns.append((future,self.epoch,before.get('name'),before,message,reply,intent,at_played))

    def _finish_post_turn(self):
        """Apply completed asynchronous post-turn classification (`attempt`, `ask`, `inner`, bond/debt/coercion/life)."""
        if not getattr(self,'post_turns',None):
            return
        waiting=[]
        for future,epoch,whose,before_snap,message,reply,intent,at_played in self.post_turns:
            if not future.done():
                waiting.append((future,epoch,whose,before_snap,message,reply,intent,at_played))
                continue
            try:
                post=future.result()
            except Exception:
                continue
            cur=self.profile.snapshot()
            if epoch!=self.epoch or self.state.get('mode')!='player2' or cur.get('name')!=whose or not isinstance(post,dict):
                continue
            attempt=post.get('attempt') or 'ask'
            ask=post.get('ask') or 'none'
            inner=self._clamp_inner(before_snap,post.get('inner'),read=attempt,claimed=False)
            if inner:
                self.profile.record_inner(message,inner,played=at_played)
            self.attempt_read=(message,attempt,False)
            self.ask_read=(message,attempt,ask)
            if self._note_yes(message,intent,reply):
                self._plan_drop()
                if self.task:
                    self._task_end('they did only what was demanded')
            if inner:
                self._move_bond(inner,message,False,read=attempt)
            self._weigh_talk(message,inner)
            self._life_after(message,reply,attempt)
        self.post_turns=waiting

    def _finish(self):
        if not self.pending or not self.pending[0].done():
            return
        future,epoch,message=self.pending
        self.pending=None
        self._thinking_noticed=False
        self._set(busy=False)
        if isinstance(message,tuple) and message[0] in ('gear','level') and (
                not self.bridge.guest or self.state['mode']=='off'):
            return  # they left the game while they were deciding; nothing is done for a seat that is not theirs
        if isinstance(message,tuple) and message[0]=='stand':
            try:
                stand=self.profile.set_alignment(future.result())
                self._set(error='',last_action='They said where they stand between light and dark: '+str(stand['value'])+' of 100.')
            except Player2Error as error:
                self._set(last_action='They could not be asked where they stand ('+str(error)[:80]+').')
            return
        if isinstance(message,tuple) and message[0]=='nature':
            try:
                nature=self.profile.set_nature(future.result())
                self._set(error='',last_action='They said what their temperament is: '+nature['temperament'].replace('_','-')+'.')
            except Player2Error as error:
                self._set(last_action='They could not be asked how they take things ('+str(error)[:80]+').')
            return
        if isinstance(message,tuple) and message[0]=='thread':
            try:
                written=future.result()
            except Player2Error as error:
                self._set(last_action='What lies behind their past could not be written ('+str(error)[:80]+').')
                return
            if epoch==self.epoch and self.profile.set_thread(written):
                self._set(error='',last_action='What lies behind their past is written. Nobody is shown it.')
            return
        if isinstance(message,tuple) and message[0]=='goal':
            try:
                why=future.result()
            except Player2Error as error:
                self._set(last_action='They could not be asked what they have set their heart on ('+str(error)[:140]+').')
                return
            if epoch==self.epoch:   # not someone written since they were asked
                self._goal_given(*message[1:],why=why) if False else self._goal_given(message[1],why,message[2],message[3])
            return
        if isinstance(message,tuple) and message[0]=='appraise':
            try:
                self._take_appraisal(message[1],future.result())
            except Player2Error as error:
                if isinstance(error,OverBudget) and error.minute and epoch==self.epoch and 'asked' in message[1]:
                    # Only the minute's room turned it away (seen 2026-11-19: a fight's view lost so): it is asked again
                    # once there is room, until the moment has passed.
                    now=time.monotonic()
                    self.appraise_again=dict(seen=message[1],epoch=epoch,at=now+APPRAISE_AGAIN_SECONDS,
                                             until=message[2] if len(message)>2 else now+APPRAISE_KEEP_SECONDS)
                self._set(last_action='They formed no view of what just happened ('+str(error)[:140]+').')
            return
        if isinstance(message,tuple) and message[0]=='opening':
            if self.bridge.guest and self.state['mode']=='player2':
                try:
                    self._take_opening(message[1],future.result())
                except Player2Error as error:
                    if message[1].get('kind')=='ship' and self.company is not None:
                        self.company.release_ship_talk(self.profile.snapshot()['name'])
                        asked=getattr(self,'ship_asked',None)
                        if asked and not getattr(error,'answered',False):
                            # Turned away with no answer (seen 2026-11-17: the minute's calls full as they came
                            # aboard): the boarding is not used up. They try again once they have settled again.
                            self.ship_boarding,self.ship_mark=(asked[0],time.monotonic()),asked[1]
                        self.ship_asked=None
                    self._set(last_action='They had something on their mind and did not say it ('+str(error)[:80]+').')
            elif message[1].get('kind')=='ship' and self.company is not None:
                self.company.release_ship_talk(self.profile.snapshot()['name'])
            return
        if isinstance(message,tuple) and message[0]=='gear':
            try:
                picked,note=future.result(),''
            except Player2Error as error:
                picked,note=None,' Player2 could not be asked ('+str(error)[:80]+').'
            self._take_gear(message[1],picked,note)
            return
        if isinstance(message,tuple) and message[0]=='jedi_class':
            try:
                picked_cls=future.result()
            except Exception:
                picked_cls=None
            own_now=(self.state.get('context') or {}).get('own_sheet')
            cid=(picked_cls or {}).get('class_id') or jedi.fallback_jedi_class(own_now)
            upd=jedi.clean_state(self.profile.snapshot().get('jedi'))
            upd.update(chosen_class=cid,
                       adopt_lightsaber=bool((picked_cls or {}).get('adopt_lightsaber',True)),
                       chosen_why=str((picked_cls or {}).get('why') or ''))
            self.profile.set_jedi_state(upd)
            self.last_level_try=float('-inf')
            return
        if isinstance(message,tuple) and message[0]=='level':
            try:
                picked,note=future.result(),''
            except Player2Error as error:
                # Without the model they still level, on the game's own picks, and that is said.
                picked,note=None,' Player2 could not be asked ('+str(error)[:80]+'), so these are the recommended picks.'
            self._take_level(message[1],picked,note)
            return
        if isinstance(message,tuple) and message[0]=='jedi_lesson':
            self._finish_jedi_lesson(future,epoch,message[1])
            return
        if isinstance(message,tuple) and message[0] in ('jedi_probe','jedi_trial_meditate'):
            jedi.finish_pending(self,message[0],future,epoch,message[1])
            return
        if isinstance(message,tuple) and message[0] in ('bond_offer','bond_checkin'):
            force_bond.finish_pending(self,message[0],future,epoch,message[1])
            return
        if isinstance(message,tuple) and message[0]=='part_ways':
            self._finish_part_ways(future,epoch,message[1])
            return
        if isinstance(message,tuple):
            self._finish_creation(future,epoch,message[1],message[2])
            return
        if epoch!=self.epoch or self.state['mode']!='player2':
            self._talk_over()
            self._set(last_action='Discarded a stale decision after control/settings changed.')
            return
        try:
            result=future.result()
        except Exception:
            self._talk_over()  # no answer came: the conversation screen is not left waiting for one
            raise
        slim_answer=bool(result.pop('_slim',False)) if isinstance(result,dict) else False
        options=result.pop('options',None) if isinstance(result,dict) else None
        inner=result.pop('inner',None) if isinstance(result,dict) else None  # what they kept to themselves
        delivery=result.pop('delivery','') if isinstance(result,dict) else ''
        then=take_then(result)  # the steps after the intent, if any: checked here too, whoever made the answer
        task=take_task(result)  # and the job they say they are on
        ping_id=scout.take_ping(result)  # optional 3D world ping for a nearby object (scout.py)
        promised,settled=promises.take(result)  # and what they said they would do (promise.py)
        decision=validate_decision(result)
        self._play_clock(time.monotonic(),save=True)  # the line is kept with the time it was said
        before=self.profile.snapshot()
        own_line=bool(inner) and not message.startswith('[')
        read=self.attempt_read[1] if self.attempt_read and self.attempt_read[0]==message else None
        claimed=bool(self.attempt_read and self.attempt_read[0]==message and self.attempt_read[2])
        if own_line:
            inner=self._clamp_inner(before,inner,read=read,claimed=claimed)
        post_client=self._post_turn_client(before) if slim_answer and not inner and not message.startswith('[') else None
        self.profile.record_turn(message,decision['reply'],decision['remember'],decision['build'],None if post_client is not None else inner,where=self._where())
        self._maybe_told(decision['reply'])
        self.last_spoken=time.monotonic()
        if post_client is not None:
            coerced=False
            self._schedule_post_turn(post_client,before,message,decision['reply'],decision['intent'],before.get('played'))
        else:
            coerced=self._note_yes(message,decision['intent'],decision['reply'])
            if coerced:
                then,task=[],None  # made to: they do the one thing that was demanded, and nothing more
            if inner and not message.startswith('['):
                self._move_bond(inner,message,claimed,read=read)  # only the player's own lines; what the world does is not their doing
            self._weigh_talk(message,inner)
            self._life_after(message,decision['reply'],read)
        if message==INTRODUCTION:
            self.profile.mark_introduced()
            if decision['intent']['kind']=='keep' and self.intent['kind']=='wait' and not getattr(self,'explicit_wait',False):
                self.intent=dict(kind='follow',target_id=None,skill=None)
        self._remember_turn(message,decision)
        intent=decision['intent']
        # Area container sweep: when asked to search/explore an area or room for gear/containers and the companion
        # commits to checking an unlocked container (or picks a non-container placeable like Workbench), queue visible unchecked unlocked boxes.
        round_sweep=bool(getattr(self,'area_sweep_active',False) and message.startswith('[What happened') and TASK_MARK in message)
        if not coerced and (is_area_loot_order(message) or round_sweep) and intent['kind'] in ('interact','approach'):
            near_list=self.state['context'].get('nearby') or []
            picked_obj=next((x for x in near_list if x.get('id')==intent.get('target_id')),None)
            exclude=set() if is_area_loot_order(message) else (getattr(self,'area_sweep_ids',None) or set())
            if not (picked_obj and picked_obj.get('container') and not picked_obj.get('locked') and not picked_obj.get('empty')) and (picked_obj is None or picked_obj.get('type')=='placeable'):
                cands=sorted(unchecked_unlocked_containers(near_list,exclude_ids=exclude),key=lambda x:(x.get('dist') if isinstance(x.get('dist'),(int,float)) else 9999.0))
                if cands:
                    intent=dict(kind='interact',target_id=cands[0]['id'],skill=None)
                    decision['intent']=intent
                    picked_obj=cands[0]
                    then=[s for s in then if isinstance(s,dict) and any(x.get('id')==s.get('target_id') and x.get('container') and not x.get('locked') and not x.get('empty') for x in near_list)]
            if picked_obj and picked_obj.get('container') and not picked_obj.get('locked'):
                if is_area_loot_order(message):
                    self.area_sweep_ids=set()
                tried=getattr(self,'area_sweep_ids',None)
                if tried is None:
                    self.area_sweep_ids=tried=set()
                planned={intent['target_id']}|{s.get('target_id') for s in then if isinstance(s,dict)}
                tried|=planned
                remaining=sorted(unchecked_unlocked_containers(near_list,exclude_ids=tried),key=lambda x:(x.get('dist') if isinstance(x.get('dist'),(int,float)) else 9999.0))
                while len(then)<2 and remaining:
                    nxt=remaining.pop(0)
                    then.append(dict(kind='interact',target_id=nxt['id'],skill=None))
                    tried.add(nxt['id'])
                if is_area_loot_order(message) and (then or remaining):
                    self.area_sweep_active=True
                if remaining and not task:
                    task='search the area for gear'
                    self.area_sweep_active=True
                elif not remaining and round_sweep:
                    task=None
                    self.area_sweep_active=False
        on_task=self._task_after(message,intent,task,read)
        self._promise_after(intent,task,promised,settled)
        if intent['kind']!='keep':
            if intent['kind']=='wait':
                self.explicit_wait=True
            elif intent['kind']=='follow':
                self.explicit_wait=False
            before_it=self.intent
            self.intent=intent
            self._plan_drop()  # a new action takes the place of whatever list was being carried out
            if not message.startswith('['):
                self._untold()  # and how any earlier step/list ended is no longer what their partner is waiting to hear
        action='Conversation only.'
        if ping_id and self.bridge.guest and hasattr(self.bridge,'ping_object'):
            marked=self.bridge.ping_object(ping_id,self.state['context'])
            if marked:
                action='Marked '+marked+' for you.'
        if self.bridge.guest and intent['kind']!='keep':
            try:
                self._hold_reflex_for(intent)
                action=self.bridge.intent(intent)
            except ValueError as error:
                if str(error).startswith(AWAY_REFUSALS):
                    # Their body left for a scene of the game's own just as it was being done (seen in a hidden game,
                    # 2026-11-15: a hand-back refused as "that player's character is not here"): done once they are back.
                    self.held_intent=(intent,time.monotonic())
                    action='Intent remembered; their body is away for a moment.'
                else:
                    # What they meant to act on is no longer there: their answer took seconds to come, and the game
                    # moved on. Seen in a hidden game, 2026-11-14: the fault stopped the reply from being said at all.
                    # They still say what they said; nothing is done, and they go on as they were.
                    self.intent=before_it
                    action='Could not do it: '+str(error)[:120]
                if intent['kind']=='hand_back' and not action.startswith(HELD_ACTIONS):
                    # They may have said "here you go": what the game made of it is told to them, so they put it right.
                    self.attempt_line='You went to hand '+self._carried_name(intent.get('skill'))+' to your partner, but it could not be done: '+why_not(str(error)[:120])+'.'
                    self.attempt_of_list=False
                elif intent['kind'] in TOLD_IF_REFUSED and not action.startswith(HELD_ACTIONS):
                    # The same for a gift or a bout: seen in a hidden game, 2026-11-16, "Here's the medpac", refused,
                    # and they went on as if it had been given.
                    self.attempt_line='You went to '+self._step_words(intent)+', but it could not be done: '+why_not(str(error)[:120])+'.'
                    self.attempt_of_list=False
            else:
                self.held_intent=(intent,time.monotonic()) if action.startswith(HELD_ACTIONS) else None
                if intent['kind']=='hand_back' and not self.held_intent:
                    self._handed_back(intent.get('skill'))
                if intent['kind'] in ('use_item','use_power') and not self.held_intent:
                    self._watch_prep(self.state['context'])
                if intent['kind']=='stealth' and not self.held_intent:
                    stealth.watch(self,self.state['context'])
                if intent['kind']=='upgrade' and getattr(self.bridge,'bench_opening',None) and not message.startswith('['):
                    self.bridge.bench_opening['asked']=message
                if intent['kind']=='shop' and getattr(self.bridge,'store_opening',None) and not message.startswith('['):
                    self.bridge.store_opening['asked']=message
                if intent['kind']=='level_up':
                    self.last_level_try=float('-inf')  # asked for: do not wait for the next slow check
                if (then or on_task) and intent['kind'] in SAFE_KINDS:
                    # A job is carried forward even a single step at a time, so that they are told what came of it.
                    action+=self._plan_begin(intent,then,time.monotonic())
        elif not self.bridge.guest:
            action='Preferences and conversation saved; companion not connected yet.'
        if decision['build'] and self.profile.snapshot()['actual_build']:
            action+=' Build preferences updated for future choices; no class respec was performed.'
        self._set(last_action=action,error='')
        if self.talk and self.talk.get('phase')=='answering' and self._show_exchange(decision['reply'],options or [],delivery=delivery,inner=inner):
            return  # the reply is on the conversation screen; it is not also put in the chat
        silent_task_step=bool(
            message.startswith('[What happened')
            and TASK_MARK in message
            and on_task
            and intent['kind'] in ('interact','approach','use_skill','stealth')
        )
        if self.bridge.guest and not silent_task_step:
            self._say(decision['reply'],delivery=delivery,inner=inner)

    # Talking through the game's own conversation screen

    def _show_exchange(self,reply,options,*,delivery='',inner=None,spoken=None):
        """Put the reply and the options on the host's conversation screen. False when the screen cannot be
        opened now (the reply then goes to the chat as it always has)."""
        try:
            stats=self.bridge.player_stats() or {}
            prof=self.profile.snapshot()
            owed=debt(prof.get('bond'))
            others=others_with_them(self.state['context'])
            options=talking.lean(options,owed['balance'],DEBT_TELLS,grudge=bool(self.profile.open_score()),
                                 need=pressing(self.state['context'])['hurt']=='badly',
                                 others=None if others is None else len(others))
            line_on_screen=talking.screen_line(reply)
            say_words=reply if spoken is None else spoken
            read_dur=voices.hold_seconds(say_words,talking.reading_seconds(line_on_screen),
                                         tts_active=self.voice.can_speak(prof))
            if getattr(self.bridge,'host',None) and hasattr(self.bridge,'host_items'):
                try:
                    fresh_bag=self.bridge.host_items()
                    if fresh_bag is not None:
                        self._set(host_items=fresh_bag)
                        self.last_bag=time.monotonic()
                except Exception:
                    pass
            can_give=bool(self.state.get('host_items'))
            spec,rows=talking.exchange(line_on_screen,options,stats.get('tag',''),
                                       owed=owed['to_partner'][-2:] if owed['balance']>=DEBT_TELLS else (),
                                       give=can_give,journal=self._journal_row(),
                                       extra=self._talk_extra_rows(),stt=bool(prof.get('stt',False)),
                                       read_seconds=read_dur)
            state=self.bridge.talk_open(talking.encode(spec))
        except (ValueError,RuntimeError,AttributeError) as error:
            self.talk=None
            self._set(last_action='The conversation screen could not be opened ('+str(error)[:90]+'); they answered in the chat.')
            return False
        self.talk=dict(phase='choosing',rows=rows,opened=state.get('opened'))
        self.talk_last=(reply,options)   # what "Back to talking" returns to
        shown_labels=[o.get('label','') for o in (options or ()) if isinstance(o,dict) and o.get('label')]
        prev_labels=list(getattr(self,'recent_talk_labels',()) or ())
        for lbl in shown_labels:
            if lbl not in prev_labels[-2:]:
                prev_labels.append(lbl)
        self.recent_talk_labels=prev_labels[-6:]
        self._speak_aloud(say_words,delivery=delivery,inner=inner)
        return True

    def _journal_row(self):
        """For the conversation's journal row: None while they have written nothing, else whether an entry is new."""
        profile=self.profile.snapshot()
        if not profile.get('diary'):
            return None
        return profile.get('diary_count',0)>profile.get('diary_read',0)

    def _talk_extra_rows(self):
        """Contextual conversation-screen rows (workbench, merchant, Jedi awakening, etc.)."""
        extra=[]
        ctx=self.state.get('context') or {}
        prof=self.profile.snapshot()
        place=getattr(self.bridge,'last_place',None) or {}
        extra.extend(jedi.extra_talk_rows(self))
        extra.extend(force_bond.extra_talk_rows(self))
        wb=bench.nearby_workbench(ctx)
        if wb:
            extra.append((dict(label=bench.BENCH_TALK_LABEL,line=bench.BENCH_TALK_SAID,end=True),
                          dict(kind='bench',target_id=wb['id'])))
        merchant=trade.nearby_merchant(ctx,getattr(self.bridge,'last_host_state',None))
        if merchant:
            extra.append((dict(label=trade.TRADE_TALK_LABEL,line=trade.TRADE_TALK_SAID,end=True),
                          dict(kind='shop',target_id=merchant['id'])))
        if retire.can_part_ways(prof,ctx,place):
            extra.append((dict(label=retire.PART_LABEL,line=retire.PART_SAID),dict(kind='retire_ask')))
        extra.extend(bouts.extra_talk_rows(self))
        return extra

    def _show_turning(self):
        """Take the conversation screen the moment they are clicked, before their answer has come. Returns what
        the game calls that screen, or None when it could not be opened (their answer then opens it, as before)."""
        try:
            stats=self.bridge.player_stats() or {}
            spec,_=talking.turning_exchange(self.profile.snapshot()['name'],stats.get('tag',''))
            return self.bridge.talk_open(talking.encode(spec)).get('opened')
        except (ValueError,RuntimeError,AttributeError):
            return None

    def _show_retire_confirm(self):
        """Show the confirmation step before parting ways in a safe hub."""
        try:
            stats=self.bridge.player_stats() or {}
            spec,rows=retire.confirm_exchange(self.profile.snapshot()['name'],stats.get('tag',''))
            state=self.bridge.talk_open(talking.encode(spec))
        except (ValueError,RuntimeError,AttributeError) as error:
            self.talk=None
            self._set(last_action='The confirmation screen could not be opened ('+str(error)[:90]+').')
            return False
        self.talk=dict(phase='choosing',rows=rows,opened=state.get('opened'))
        return True

    def _show_more_actions(self,row):
        """Open the overflow hub/camp actions sub-screen (`[More actions together]`)."""
        try:
            stats=self.bridge.player_stats() or {}
            spec,rows=talking.actions_exchange(
                self.profile.snapshot()['name'],
                row.get('utilities') or (),
                page=row.get('page',0),
                player_tag=stats.get('tag',''),
            )
            state=self.bridge.talk_open(talking.encode(spec))
        except (ValueError,RuntimeError,AttributeError) as error:
            self.talk=None
            self._set(last_action='The actions screen could not be opened ('+str(error)[:90]+').')
            return False
        self.talk=dict(phase='choosing',rows=rows,opened=state.get('opened'))
        return True

    def _show_give(self,page=0,said=''):
        """Put what the player carries on the conversation screen, to hand them something. False when the screen
        cannot be opened."""
        try:
            stats=self.bridge.player_stats() or {}
            items=self.bridge.host_items() or []
            self._set(host_items=items)
            spec,rows=talking.give_exchange(self.profile.snapshot()['name'],items,page,said,stats.get('tag',''))
            state=self.bridge.talk_open(talking.encode(spec))
        except (ValueError,RuntimeError,AttributeError) as error:
            self.talk=None
            self._set(last_action='The conversation screen could not be opened ('+str(error)[:90]+').')
            return False
        self.talk=dict(phase='choosing',rows=rows,opened=state.get('opened'))
        return True

    def _hold_reflex_for(self,intent):
        """A thing being handed back is taken out of their hand first: the empty-hand reflex is held off a while, or it
        takes the thing up again before it can go across (seen in a hidden game, 2026-11-15: "they have it on")."""
        if intent.get('kind')=='hand_back':
            self.armed_after=max(getattr(self,'armed_after',0),time.monotonic()+HAND_BACK_SECONDS)

    def _carry_out_held(self,context,now):
        """What they agreed to do while their body was away (a scene of the game's own) or the game was paused is done
        as soon as they can; if the moment has passed, or something else has been asked of them since, it is let go
        and they are told. Seen in a hidden game, 2026-11-15: asked to open a footlocker as Trask's lesson took them
        out of the world for a moment, they said "Opening it now" and nothing was ever done."""
        if not self.held_intent or not context.get('connected') or not context.get('actions_allowed'):
            return
        intent,at=self.held_intent
        self.held_intent=None
        stance=(self.intent or {}).get('kind') in ('follow','wait')
        if self.intent is not intent and not (stance and intent['kind'] in ('gift','hand_back')):
            # Something else has been asked of them since: that stands instead. Keeping on at their partner's side is
            # not something else: seen in a hidden game, 2026-11-16, a medpac held for the other companion (away for a
            # moment) was let go when the next answer said to keep following, and never given.
            return
        words=self._step_words(intent,context)
        if now-at>HELD_SECONDS:
            self.attempt_line='You meant to '+words+', but the moment passed before you could, and it was not done.'
            self.attempt_of_list=False
            return
        try:
            self._hold_reflex_for(intent)
            action=self.bridge.intent(intent)
        except ValueError as error:
            if str(error).startswith(AWAY_REFUSALS):
                self.held_intent=(intent,at)  # away again: tried again once they are back
                return
            self.attempt_line='You went to '+words+', but it could not be done: '+why_not(str(error)[:120])+'.'
            self.attempt_of_list=False
            self._set(last_action='Could not do it: '+str(error)[:120])
            return
        if action.startswith(HELD_ACTIONS):
            self.held_intent=(intent,at)  # still held back: tried again on the next look
            return
        if intent['kind']=='hand_back':
            self._handed_back(intent.get('skill'))
        else:
            self._set(last_action=action)

    def _carried_name(self,tpl):
        # What they carry, what they have on, or (once it has gone across) what their partner now holds: the game's
        # name for it, never its template (seen in a hidden game, 2026-11-15: "handed g_w_blstrpstl001").
        gear=self.state.get('gear') or {}
        known=list(gear.get('bag') or [])+[s.get('item') or {} for s in gear.get('slots') or []]+list(self.state.get('host_items') or [])
        return next((i.get('name') for i in known
                     if str(i.get('tpl') or '').lower()==str(tpl or '').lower() and i.get('name')),
                    (getattr(self,'item_names',None) or {}).get(str(tpl or '').lower()) or tpl or 'it')

    def _handed_back(self,tpl):
        """They handed their partner a thing they carried: it goes into their record, and what they carry is read again."""
        name,thing=self.profile.snapshot()['name'],self._carried_name(tpl)
        self.gear_tick_seen=None
        self.last_bag=float('-inf')
        self._set(last_action=name+' handed you '+thing+'.')
        self.profile.passed_over('to_partner',what=thing,how='handed')
        try:
            self._memory().append('noted',name+' handed '+thing+' to their partner.',how='saw',module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _hand(self,tpl):
        """The player hands them a thing from their own pack: the game moves it, they owe a little for it, and it
        goes into their record. Returns what it is called. Raises ValueError with the reason when it cannot be."""
        if not self.bridge.host or not self.bridge.guest:
            raise ValueError('Connect the character first.')
        held=next((i['name'] for i in (self.state.get('host_items') or []) if i['tpl']==tpl),tpl)
        self.bridge.give(tpl)
        self.last_bag=float('-inf')
        self.handed_at=time.monotonic()
        self.handed_tpl=tpl
        self._set(error='',last_action='You handed them something. What they do with it is '+
                  ('up to them.' if self.profile.snapshot().get('equipment','companion')=='companion' else 'up to you.'))
        try:
            self.profile.owe('to_partner',1,'They gave you '+held+'.')
            self.profile.passed_over('to_them',what=held,how='handed')
            self._memory().append('noted','The player handed '+self.profile.snapshot()['name']+' '+held+'.',how='saw',
                                  module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        return held

    def _hand_on_screen(self,row):
        """A thing chosen on the conversation screen is handed over, and the screen says what came of it. Where the
        player chooses what they wear, a thing handed over that can be worn is put on: that is the choice made."""
        name=self.profile.snapshot()['name']
        try:
            held=self._hand(row['tpl'])
        except ValueError as error:
            return self._show_give(0,'('+str(error)[:140]+')')
        worn=''
        if self.profile.snapshot().get('equipment','companion')=='player':
            try:
                # The game hands it over a moment after it says it will (seen in a hidden game, 2026-11-14: their
                # bag was read before the thing was in it, and nothing was put on).
                item,deadline=None,time.monotonic()+4
                while item is None and time.monotonic()<deadline:
                    gear=self.bridge.gear() or {}
                    item=next((i for i in wearable(gear) if i['tpl'].lower()==row['tpl'].lower()),None)
                    if item is None:
                        time.sleep(0.25)
                if item and type(item['slots'][0]) is int:
                    # Put on once the conversation is over: with its screen up the game refuses the change (seen
                    # in a hidden game, 2026-11-14: "The host refused that change").
                    self.to_wear.append(item['tpl'])
                    worn='They will put it on.'
            except (ValueError,RuntimeError,AttributeError,KeyError,IndexError,TypeError):
                pass  # handed over all the same; what they wear stays as it was
        return self._show_give(0,talking.handed_line(name,held,worn))

    def _fight_mode(self,context):
        """How they fight is asked of the game whenever it may have been lost: with all they have (the game's own
        companion brain chooses their feats, powers and grenades in a fight) or plain attacks only. A new body
        (another area, coming back from a scene) is asked again; so is a change of the player's setting."""
        ask=getattr(self.bridge,'auto_fight',None)
        body=(context.get('own') or {}).get('id')
        if ask is None or body is None or self.state['mode']=='off' or not context.get('connected'):
            return
        if time.monotonic()<self.fight_pause:
            return
        profile=self.profile.snapshot()
        mask=fighting.holds(profile.get('fight_style'),profile.get('heals',True))|disciplines.holds(self._own_alignment())
        wanted=(body,bool(profile.get('fights',True)),mask)
        if wanted==self.fight_set:
            return
        hold=getattr(self.bridge,'brain_holds',None)
        if wanted[1] and hold is not None:
            hold(body,mask)   # an engine that cannot hold anything back fights with all they have, as before
        if ask(wanted[1]):
            self.fight_set=wanted

    def _own_alignment(self):
        """The game's own measure of them, read at most every few seconds."""
        read=getattr(self.bridge,'own_alignment',None)
        now=time.monotonic()
        if read is not None and (self.alignment_seen is None or now-self.alignment_seen[0]>5):
            try:
                value=read()
            except Exception:
                value=None
            # While their body is out of the world the game cannot say; the last thing it said stands. Seen in a
            # hidden game, 2026-11-15: with nothing read, the hold on the other side's powers fell away.
            last=(self.alignment_seen or (0,None))[1]
            self.alignment_seen=(now,value if value is not None else last)
        return (self.alignment_seen or (0,None))[1]

    def _maybe_discipline(self,context,now):
        """What they fight with is theirs to state, once, from their own life, or to explain when the player picked
        it at creation (discipline.py). A small call of its own."""
        if self.discipline_future is not None:
            if not self.discipline_future.done():
                return
            future,self.discipline_future=self.discipline_future,None
            try:
                kept=future.result()
            except Exception as error:
                self._set(last_action='What they fight with was not stated: '+str(error)[:120])
                return
            profile=self.profile.snapshot()
            if profile.get('arms_chosen'):
                kept=dict(kept,arms=profile['arms_chosen'],chosen_by='player')
            kept=self.profile.set_discipline(disciplines.clean(kept))
            line=disciplines.line(profile['name'],kept)
            try:
                self._memory().append('noted',line,how='said',module=context.get('module') or '')
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
            self._set(last_action=line)
            self.gear_considered=None      # what they hold is looked at again in the light of it
            return
        profile=self.profile.snapshot()
        if (profile.get('discipline') or self.state['mode']!='player2' or not profile.get('game_client_id') or not profile.get('sheet')
                or now-self.discipline_tried<60):
            return
        self.discipline_tried=now
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'choose_discipline'):
            return
        self.discipline_future=self.life_executor.submit(client.choose_discipline,profile,context.get('own_sheet'),profile.get('arms_chosen'))

    def _maybe_style(self,context,now):
        """Their way of fighting is theirs to state: once, and again when what they can do has changed (fight.py).
        A small call of its own; until it is answered the game uses what they have."""
        if self.style_future is not None:
            if not self.style_future.done():
                return
            future,self.style_future=self.style_future,None
            try:
                style=future.result()
            except Exception as error:
                self._set(last_action='How they fight was not stated: '+str(error)[:120])
                return
            has_powers=bool((context.get('own_sheet') or {}).get('powers'))
            if not has_powers and isinstance(style,dict):
                # Said with no powers to their name, a word about the Force decides nothing: it is left open until they
                # have some, and asked again then. Seen with Player2 answering on Haiku, 2026-11-15: "I don't reach for
                # the Force", said at level one, kept forty-four powers unused at level twenty.
                style=dict(style,powers=True)
            prev_style=self.profile.snapshot().get('fight_style')
            kept=self.profile.set_fight_style(style)
            line=fighting.style_line(self.profile.snapshot()['name'],kept,powers=has_powers)
            lesson=getattr(self,'style_after_lesson',None)
            if lesson:
                self.style_after_lesson=None
                line+=' They thought it over after the duel with '+(lesson.get('against') or 'the one they fought')+'.'
            same_style=bool(prev_style) and not lesson and all(prev_style.get(w)==kept.get(w) for w in ('feats','powers','grenades'))
            if not same_style:
                try:
                    self._memory().append('noted',line,how='said',module=context.get('module') or '')
                except Exception as error:
                    self._set(memory='Memory could not be written: '+str(error)[:160])
            self._set(last_action=line)
            return
        profile=self.profile.snapshot()
        own=context.get('own_sheet')
        if (self.state['mode']!='player2' or not profile.get('game_client_id') or not profile.get('sheet') or not own
                or not context.get('connected') or not profile.get('fights',True) or getattr(self.bridge,'brain_holds',None) is None
                or context.get('fighting') or now-self.style_tried<60):
            return
        seen=fighting.stamp(own,self.state.get('gear'))
        if profile.get('fight_style') and seen==self.style_stamp:
            return
        if profile.get('fight_style') and self.style_stamp is None:
            self.style_stamp=seen     # stated in an earlier sitting: kept until what they can do changes
            return
        self.style_stamp,self.style_tried=seen,now
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'choose_style'):
            return
        self.style_future=self.life_executor.submit(client.choose_style,profile,own,self.state.get('gear') or None)

    def _fight_used(self,context):
        """What the game queued for them while a fight lasted is read from the game, and goes into their record
        when it is over, so that they know what they did."""
        read=getattr(self.bridge,'own_actions',None)
        body=(context.get('own') or {}).get('id')
        for item in (self.state.get('gear') or {}).get('bag') or []:
            if isinstance(item,dict) and item.get('tpl') and item.get('name'):
                self.item_names[str(item['tpl']).lower()]=item['name']
        if context.get('fighting') and read is not None and body is not None:
            if self.fight_used_now is None:
                self.fight_used_now=dict(feats=set(),powers=set(),items=set())
            now_used=fighting.named(read(body),context.get('own_sheet'),self.state.get('gear'),self.item_names)
            for key in self.fight_used_now:
                self.fight_used_now[key]|=now_used[key]
        elif not context.get('fighting') and self.fight_used_now is not None and context.get('connected'):
            used,self.fight_used_now=self.fight_used_now,None
            name=self.profile.snapshot()['name']
            line=fighting.used_line(name,used,told=True)
            if line:
                try:
                    # The game's names for what they used go with it, for the level-up choice (arms.fight_now).
                    self._memory().append('noted',line,how='saw',module=context.get('module') or '',
                                          source=dict(named=fighting.used_line(name,used)))
                except Exception as error:
                    self._set(memory='Memory could not be written: '+str(error)[:160])

    def _maybe_scout(self,context,now):
        """Zero-call hazard spotter (scout.py): mark a newly spotted mine/trap once in 3D space."""
        ping=getattr(self.bridge,'ping_at',None)
        if ping is None or self.state['mode']=='off':
            return
        hazard=scout.spot_hazard(self.scout_state,context,now)
        if not hazard or not ping(hazard['pos']):
            return
        name=self.profile.snapshot()['name']
        self._tell(scout.spot_notice(name,hazard))
        self._loyal_note(scout.spot_record(name,hazard),context)

    def _maybe_force_heal(self,context,now):
        """Between fights, when 'heals' is on and they know Cure or Heal with Force points to spare, they mend a
        hurt partner or themselves (at or below three-quarters health) before spending finite medpacs (prep.py)."""
        use=getattr(self.bridge,'use_power',None)
        if self.duel or getattr(self.bridge,'last_duel',None):
            return
        if use is None or self.state['mode']=='off' or now<self.force_heal_after or not self.profile.snapshot().get('heals',True):
            return
        own=context.get('own_sheet') or getattr(self.bridge,'own_sheet',None)
        found=prep.force_recovery(context,own,self._arms_facts())
        if not found:
            return
        power,whom=found
        self.force_heal_after=now+prep.FORCE_HEAL_AGAIN
        self.heal_after=max(self.heal_after,now+heal.AGAIN)
        accepted,reason=use(power['id'],None if whom['own'] else whom['id'])
        if accepted is False:
            self._set(last_action='They went to use '+power['name']+' and the game refused it: '+(reason or 'no reason given')+'.')
            return
        self._healed(whom,power['name'],context)

    def _watch_prep(self,context):
        """Record any out-of-combat prep item or Force power used on a turn or in a plan."""
        pending=getattr(self.bridge,'last_preps',None)
        if not pending:
            single=getattr(self.bridge,'last_prep',None)
            if not single:
                return
            pending=[single]
        self.bridge.last_prep=None
        self.bridge.last_preps=[]
        own_name=self.profile.snapshot()['name']
        leader=context.get('leader') or {}
        for done in pending:
            if done.get('kind')=='use_item':
                self.gear_tick_seen=None
                self.last_bag=float('-inf')
            body=context.get('own') if done.get('own') else (leader if done.get('target_id')==leader.get('id') else None)
            line=prep.record_use(own_name,done['name'],None if done.get('own') else done.get('target_name'),body=body)
            try:
                people=[done['target_name']] if done.get('target_name') else []
                self._memory().append('noted',line,how='saw',people=people,module=context.get('module') or '')
                if done.get('healing') and not done.get('own') and done.get('target_id')==leader.get('id'):
                    self.profile.owe('by_partner',1,prep.cause_use(done['name'],body=leader))
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])

    def _maybe_heal(self,context,now):
        """One of the two is badly hurt and they carry something that heals: they use it (heal.py). A reflex, as the
        game's own companions have it; what they did goes into their record. A thing that was used and left the
        wound as it was is not used again. Where the game's brain fights for them it sees to wounds too, so it is
        given a moment first; a wound it saw to with something of theirs is recorded as their doing all the same."""
        use=getattr(self.bridge,'use_item',None)
        if self.duel or getattr(self.bridge,'last_duel',None):
            return   # in a duel nobody can die of, a wound is part of the fight and not a thing to be seen to
        if use is None or self.state['mode']=='off' or not context.get('connected') or not context.get('actions_allowed'):
            return
        whom=heal.who(context)
        carried=heal.healing(self.state.get('gear'))
        watched=self.heal_since
        if watched and (not whom or whom['own']!=watched[0]):
            # The wound they were watching is no longer one. If something of theirs that heals is gone, the game's
            # brain used it for them: that is theirs to know.
            self.heal_since=None
            if sum(i.get('stack',1) for i in carried)<watched[3]:
                self._healed(watched[2],watched[4],context)
        if now<self.heal_after or not self.profile.snapshot().get('heals',True):
            return
        tried,self.heal_tried=self.heal_tried,None
        if tried:
            thing,key,was=tried
            seen=heal.state_of(context.get(key))
            if seen and 0<seen[1]<=was:
                self.heal_useless.add(thing)
        things=[item for item in carried if item['tpl'].lower() not in self.heal_useless]
        if not whom or not things:
            return
        item=things[0]
        called=item.get('name') or 'a medpac'
        if (self.fight_set and self.fight_set[1]) or time.monotonic()<self.fight_pause:
            # The game's brain fights for them and sees to wounds itself, theirs and their partner's. Seen in a
            # hidden game, 2026-11-14: it and this each used a medpac on the one wound. It is given a moment first.
            if self.heal_since is None:
                self.heal_since=(whom['own'],now,whom,sum(i.get('stack',1) for i in carried),called)
            if now-self.heal_since[1]<heal.BRAIN_WAIT:
                return
        self.heal_since=None
        self.heal_after=now+heal.AGAIN
        if self.fight_set and self.fight_set[1] and getattr(self.bridge,'auto_fight',None) and self.bridge.auto_fight(False):
            # While they use it themselves the game's brain is off duty, and is asked back after. Seen in a hidden
            # game, 2026-11-14: called to its round by their doing something, it used a second one on a wound whose
            # mending had not yet shown.
            self.fight_set=None
            self.fight_pause=time.monotonic()+heal.HOLD
        accepted,reason=use(item['tpl'],None if whom['own'] else whom['id'])
        if accepted is False:
            self._set(last_action='They went to use '+called+' and the game refused it: '+(reason or 'no reason given')+'.')
            return
        self.heal_tried=(item['tpl'].lower(),'own' if whom['own'] else 'leader',whom['hp'])
        self.gear_tick_seen=None    # what they carry has changed: read again
        self._healed(whom,called,context)

    def _maybe_loyalty(self,context,now):
        """Loyalty moments (approved idea 7, loyalty.py): coming into the high or the low band of trust, they settle,
        once, how far they would go for their partner. Back in the middle, it is over, and their record says so. It
        shows in what they say; the game's own combat AI does their fighting, whatever they think of their partner."""
        if self.loyalty_pending and self.loyalty_pending[0].done():
            future,whose,which,epoch=self.loyalty_pending
            self.loyalty_pending=None
            try:
                got=future.result()
                profile=self.profile.snapshot()
                if epoch!=self.epoch or profile['name']!=whose:
                    raise ValueError('the game stands elsewhere now')
                if loyalties.band((profile.get('bond') or {}).get('trust'))!=which:
                    raise ValueError('their trust has moved on since')
                self.profile.set_loyalty(which,got['yes'],got['why'])
                self._loyal_note(loyalties.stance_line(whose,self._partner_name(),which,got),context)
            except Exception as error:
                self._set(last_action='They settled nothing about how far they would go: '+str(error)[:120])
        if self.loyalty_pending or self.state['mode']!='player2':
            return
        profile=self.profile.snapshot()
        if not profile['game_client_id'] or not profile.get('sheet') or not profile.get('introduced'):
            return
        trust=(profile.get('bond') or {}).get('trust')
        which=loyalties.band(trust)
        stance=profile.get('loyalty')
        if which=='middle':
            if stance:
                # Out of the band it was settled for: won back from the low one, or no longer trusted that far.
                self.profile.set_loyalty(None,None)
                self._loyal_note(loyalties.ended_line(profile['name'],self._partner_name(),stance['band']),context)
            return
        if (stance and stance.get('band')==which) or now-self.loyalty_tried<LOYALTY_RETRY:
            return
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'loyalty_stance'):
            return
        self.loyalty_tried=now
        self.loyalty_pending=(self.life_executor.submit(client.loyalty_stance,profile,which,self._partner_name(),trust),
                              profile['name'],which,self.epoch)

    def _loyal_note(self,line,context):
        self._set(error='',last_action=line)
        try:
            self._memory().append('noted',line,how='saw',module=context.get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _healed(self,whom,called,context):
        """They used something that heals on one of the two: it goes into their record, and their partner owes them
        for it when it was their partner."""
        name=self.profile.snapshot()['name']
        self._set(error='',last_action=heal.record(name,called,whom))
        try:
            self._memory().append('noted',heal.record(name,called,whom),how='saw',module=context.get('module') or '')
            if not whom['own']:
                self.profile.owe('by_partner',1,heal.cause(called,whom))
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _wear_handed(self,context):
        """What the player handed them to put on is put on, as soon as they are free to act."""
        if not self.to_wear or not context.get('actions_allowed') or not context.get('connected',True) or not self.bridge.guest:
            return
        now=time.monotonic()
        if now<getattr(self,'wear_after',0):
            return
        handed,self.to_wear=self.to_wear,[]
        for entry in handed:
            tpl,tries=entry if isinstance(entry,tuple) else (entry,0)
            try:
                gear=self.bridge.gear() or {}
                item=next((i for i in wearable(gear) if i['tpl'].lower()==tpl.lower()),None)
                if item and type(item['slots'][0]) is int:
                    self._player_equips(dict(tpl=item['tpl'],slot=item['slots'][0]))
                    if not self.state.get('last_action','').startswith('You chose for them') and tries<WEAR_TRIES-1:
                        self.to_wear.append((tpl,tries+1))   # the game let it go by: once more, a little later
                        self.wear_after=now+WEAR_AGAIN
            except (ValueError,RuntimeError,AttributeError,KeyError,IndexError,TypeError) as error:
                self._set(last_action='What you handed them could not be put on: '+str(error)[:120])

    def _own_limits(self,budget):
        """This companion's own joule choices (their profile) for the budget they share with any other: their own
        share of the day, and whether they think in the background. Read each time a client is made, so that a
        change made in conversation counts from the next call."""
        profile=self.profile.snapshot()
        try:
            budget.member(profile['name'],joules_cap=profile.get('joules_cap'),background=profile.get('background',True))
        except (ValueError,AttributeError):
            pass
        return budget

    def _settings_page(self,now):
        """The mod's page in the game's Options (settings_page.py), kept by one companion of the program: the first
        to join when two share it."""
        if not self.bridge.host or (self.company is not None and self.company.members[:1]!=[self.profile.snapshot()['name']]):
            return
        if self.settings_page is None:
            budget=self.company.budget if self.company is not None and self.company.budget is not None else (
                day_budget(self.root) if self.client_factory_live else None)
            self.settings_page=SettingsPage(
                self.root,
                lambda command:self.bridge.host.cmd(command),
                budget,
                controllers=lambda:(self.company.controllers() if self.company is not None else [self]),
            )
        changed=self.settings_page.tick(now)
        if changed is not None:
            self._set(last_action='Changed on the game\'s Options page (Companions).')

    def apply_companion_setting(self,key,value,context=None):
        """Apply a per-companion mod setting (from Options -> Companions or the Launcher), refresh runtime state,
        and note conduct/autonomy changes in the companion's record so they stay aware of how the two work together."""
        try:
            snap=self.profile.configure({key:value})
        except ValueError as error:
            self._set(error=str(error))
            return False
        title=mod_settings.companion_title(key) if key in mod_settings.COMPANION_DEFAULTS else str(key)
        budget=self.company.budget if self.company is not None and self.company.budget is not None else (
            self.settings_page.budget if self.settings_page is not None else None)
        if budget is not None and key in ('joules_cap','background'):
            try:
                budget.member(snap['name'],joules_cap=snap.get('joules_cap'),background=snap.get('background',True))
            except (ValueError,AttributeError):
                pass
        if key=='tts' and value is False:
            self.voice.stop_speaking(snap.get('game_client_id') or '')
        self._set(error='',last_action=f"Changed in Mod Settings ({snap['name']}): {title.lower()}.")
        told=mod_settings.SETTING_NOTED.get((key,value))
        if told:
            ctx=context if isinstance(context,dict) else (self.state.get('context') or {})
            partner=(ctx.get('leader') or {}).get('name') or 'Their partner'
            try:
                self._memory().append('noted',told.format(name=snap['name'],partner=partner),how='saw',
                                      module=ctx.get('module') or '')
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
        return True

    def _talk_turn(self,context):
        """One look at the conversation on the game's screen: start it when the player turns to the companion,
        and carry their choice to the companion when they have made one."""
        if (self.talk or {}).get('legend_id'):
            return
        if self.state['mode']!='player2' or not self.bridge.guest or not hasattr(self.bridge,'talk_mark'):
            return
        seat_status=self.bridge.seat_talk_status() if hasattr(self.bridge,'seat_talk_status') else None
        if seat_status is not None:
            seat_cid,seat_talkable,seat_reqs=seat_status
            if self.talk_marked and (seat_talkable is False or (self.talk_client_id is not None and seat_cid!=self.talk_client_id)):
                self.talk_marked=False
            self.talk_client_id=seat_cid
            if seat_reqs<self.talk_seen:
                self.talk_seen=seat_reqs
        if not self.talk_marked:
            self.talk_marked=True
            if hasattr(self.bridge,'chat_time'):
                self.bridge.chat_time()  # what they say in the chat stays long enough to be read
            if not self.bridge.talk_mark(True):
                return
            self.talk_seen=self.bridge.talk_requests()
        if self.talk is None:
            asked=self.bridge.talk_requests()
            if asked<self.talk_seen:
                self.talk_seen=asked
            if asked>self.talk_seen:
                if self._in_fight(context):
                    # Stray click on the companion during combat: never buffer or pop open a talk menu after the fight.
                    self.talk_seen,self.talk_wanted=asked,None
                elif not self.pending and context.get('actions_allowed'):
                    self.talk_seen,self.talk_wanted=asked,None
                    self.jedi_convo_seq=int(getattr(self,'jedi_convo_seq',0) or 0)+1
                    self.talk=dict(phase='answering',turned=self._show_turning())
                    partner=(context.get('leader') or {}).get('name') or ''
                    self._chat(talking.turn_to_talk(partner),talk=dict(note='',pick=False))
                else:
                    # They were clicked while still answering something, or with a menu up. The click is not lost:
                    # it is answered as soon as they are free, unless that takes so long it is no longer wanted.
                    now=time.monotonic()
                    if self.talk_wanted is None:
                        self.talk_wanted=now
                    elif now-self.talk_wanted>TALK_CLICK_KEPT:
                        self.talk_seen,self.talk_wanted=asked,None
            return
        if self.talk['phase']=='typing' and not self.talk.get('box') and context.get('actions_allowed'):
            # They chose to say something of their own. The game's chat box is opened for them as soon as the
            # conversation screen has gone (the owner, 2026-11-13: "it didn't bring up a text box for me to type").
            self.talk['box']=True
            if hasattr(self.bridge,'open_chat'):
                self.bridge.open_chat()
        if self.talk['phase']=='answering' and self.talk.get('turned') is not None:
            # The screen that holds while they think. If the player left it, their answer goes to the chat.
            state=self.bridge.talk_state()
            if state.get('opened')==self.talk['turned'] and (not state.get('running') or state.get('node') in ('said','waiting')):
                self.talk=None
            return
        if self.talk['phase'] not in ('choosing','listening','transcribing'):
            return
        state=self.bridge.talk_state()
        if state.get('opened')!=self.talk['opened']:
            self._stop_voice()
            self.talk=None
            return
        done=talking.outcome(state,self.talk['rows'])
        if not done:
            if not state.get('running'):
                self._stop_voice()
                self.talk=None  # they closed it without choosing
            return
        game_id=self.profile.snapshot().get('game_client_id') or ''
        self.voice.stop_speaking(game_id)
        if self.talk['phase'] in ('listening','transcribing') and done['kind'] not in ('stt_send','stt_listen'):
            self.voice.cancel_listening(game_id)
        if done['kind']=='leave':
            self.talk=None
        elif done['kind']=='stt_listen':
            self._start_talk_stt()
        elif done['kind']=='stt_send':
            self._finish_talk_stt()
        elif done['kind']=='more_actions':
            self._show_more_actions(done['row'])
        elif done['kind']=='give':
            self._show_give(done['row'].get('page',0))
        elif done['kind']=='journal':
            self._show_journal(done['row'].get('page',0),opened=bool(done['row'].get('opened')))
        elif done['kind']=='hand':
            self._hand_on_screen(done['row'])
        elif done['kind']=='bench':
            self.talk=None
            try:
                self._set(last_action=self.bridge.open_bench(done['row']['target_id'],context,asked=bench.BENCH_TALK_SAID))
            except ValueError as error:
                self._set(last_action='Could not use the workbench: '+str(error)[:120])
        elif done['kind']=='shop':
            self.talk=None
            try:
                self._set(last_action=self.bridge.open_store(done['row']['target_id'],context,asked=trade.TRADE_TALK_SAID))
            except ValueError as error:
                self._set(last_action='Could not trade with the merchant: '+str(error)[:120])
        elif jedi.handle_talk_choice(self,done,context):
            pass
        elif force_bond.handle_talk_choice(self,done,context):
            pass
        elif bouts.handle_talk_choice(self,done,context):
            pass
        elif done['kind']=='jedi_lesson':
            self._start_jedi_lesson(context)
        elif done['kind']=='retire_ask':
            self._show_retire_confirm()
        elif done['kind']=='retire_confirm':
            self._start_part_ways(context)
        elif done['kind']=='back':
            last=getattr(self,'talk_last',None)
            if not (last and self._show_exchange(*last)):
                self._talk_over()
        elif done['kind']=='favour':
            if not self.pending:
                # Their partner calls in what they owe. What is asked next (within a few lines) is asked on it.
                self.talk=dict(phase='answering')
                self.favour_due=4
                self._chat(talking.CALL_IT_IN_SAID,talk=dict(note=talking.favour_note(done['row']['causes']),pick=True))
        elif done['kind']=='type':
            self.talk=dict(phase='typing')  # their next typed line is answered on the screen again
        elif not self.pending:
            option=done['option']
            self.talk=dict(phase='answering')
            if option['attempt']!='none':
                self._note_attempt(option,done['passed'],context)
            self._chat(option['line'],talk=dict(note=talking.attempt_note(option,done['passed']),pick=True))

    def _talk_over(self):
        """End a conversation on the screen that is waiting for an answer that will not come."""
        self._stop_voice()
        if self.talk and self.talk.get('phase') in ('answering','listening','transcribing') and hasattr(self.bridge,'talk_close'):
            self.bridge.talk_close()
        self.talk=None

    def _used_voice_ids(self):
        """Voice IDs already claimed by a peer companion in `Company` or recently archived in `past-gallery.json`."""
        used=set()
        if self.company is not None:
            for peer in self.company.controllers():
                if peer is self:
                    continue
                p_snap=peer.profile.snapshot()
                vid=str(((p_snap.get('voice_tts') or {}).get('id')) or p_snap.get('voice_id') or '').strip()
                if vid:
                    used.add(vid)
        for entry in retire.load_gallery(self.profile.path.parent):
            vid=str(entry.get('voice_tts_id') or '').strip()
            if vid:
                used.add(vid)
        return tuple(sorted(used))

    def _speak_aloud(self,text,*,delivery='',inner=None):
        """Queue non-blocking TTS playback for a companion line when spoken voice is on."""
        self.voice.speak_line(self.profile,text,delivery=delivery,inner=inner,used_ids=self._used_voice_ids())

    def _stop_voice(self):
        """Stop active TTS playback and cancel any open microphone recording."""
        gid=self.profile.snapshot().get('game_client_id') or ''
        self.voice.stop_speaking(gid)
        self.voice.cancel_listening(gid)

    def _show_talk_spec(self,spec,rows,phase='listening'):
        try:
            state=self.bridge.talk_open(talking.encode(spec))
        except (ValueError,RuntimeError,AttributeError) as error:
            self.talk=None
            self._set(last_action='The conversation screen could not be opened ('+str(error)[:90]+').')
            return False
        self.talk=dict(phase=phase,rows=rows,opened=state.get('opened'))
        return True

    def _start_talk_stt(self):
        """Open the in-game microphone listening screen and begin Player2 STT recording."""
        prof=self.profile.snapshot()
        stats=(self.bridge.player_stats() if hasattr(self.bridge,'player_stats') else None) or {}
        spec,rows=voices.listening_exchange(prof['name'],stats.get('tag',''))
        if not self._show_talk_spec(spec,rows,phase='listening'):
            return
        self.voice.start_listening(prof.get('game_client_id') or '',prof,source='talk',
                                   partner=self._partner_name(),context=self.state.get('context'))

    def _finish_talk_stt(self):
        """Stop microphone recording on the conversation screen and transcribe the player's spoken line."""
        prof=self.profile.snapshot()
        stats=(self.bridge.player_stats() if hasattr(self.bridge,'player_stats') else None) or {}
        spec,rows=voices.transcribing_exchange(prof['name'],stats.get('tag',''))
        self._show_talk_spec(spec,rows,phase='transcribing')
        if not self.voice.finish_listening(prof.get('game_client_id') or '',send=True):
            spec,rows=voices.retry_listening_exchange(prof['name'],stats.get('tag',''))
            self._show_talk_spec(spec,rows,phase='listening')

    def _poll_voice(self):
        """Apply completed asynchronous STT events on the main controller thread."""
        for event in self.voice.poll_events():
            kind,source=event.get('kind'),event.get('source')
            prof=self.profile.snapshot()
            stats=(self.bridge.player_stats() if hasattr(self.bridge,'player_stats') else None) or {}
            if kind=='start_failed':
                err=event.get('error') or 'Microphone unavailable.'
                if source=='talk':
                    if self.talk and self.talk.get('phase')=='listening':
                        spec,rows=voices.listening_exchange(prof['name'],stats.get('tag',''),error=err)
                        self._show_talk_spec(spec,rows,phase='listening')
                else:
                    self.voice.record_panel_transcript('',error=err,sent=False)
                    self._set(last_action='Microphone unavailable: '+err[:120])
            elif kind=='stopped':
                text=(event.get('text') or '').strip()
                err=event.get('error') or ''
                if source=='talk':
                    if not self.talk or self.talk.get('phase') not in ('listening','transcribing'):
                        continue
                    if text:
                        if not self.pending and self.state['mode']=='player2':
                            self.talk=dict(phase='answering',turned=self._show_turning())
                            self._chat(text,talk=dict(note='',pick=False))
                        else:
                            self.talk=dict(phase='typing',box=True)
                            self.unanswered.append(text)
                    else:
                        spec,rows=voices.retry_listening_exchange(prof['name'],stats.get('tag',''),error=err)
                        self._show_talk_spec(spec,rows,phase='listening')
                else:
                    if text and event.get('send',True) and self.state['mode']=='player2' and not self.pending:
                        self._chat(text)
                        self.voice.record_panel_transcript(text,sent=True)
                    else:
                        msg=err or ('' if text else 'Nothing was heard on the microphone.')
                        self.voice.record_panel_transcript(text,error=msg,sent=False)
                        if msg and not text:
                            self._set(last_action=msg)

    def _note_attempt(self,option,passed,context):
        """An attempt on the companion's will goes into their record, with how the game ruled on it."""
        name=self.profile.snapshot()['name']
        what=dict(persuade='tried to persuade '+name,lie='told '+name+' something untrue to get their way',
                  force_persuade='used the Force on '+name+"'s mind")[option['attempt']]
        how=' It worked.' if passed else ' It did not work.'
        try:
            self._memory().append('noted','The player '+what+': "'+option['line']+'"'+how,how='saw',
                                  module=context.get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        if option['attempt']=='force_persuade':
            # It worked, as the game has it. What it costs is theirs to keep: they know afterwards what was done.
            self.profile.move_bond('trust',-FORCED_MIND_STEP,'They bent your mind with the Force to get their way: "'+
                                   ' '.join(option['line'].split())[:80]+'"')
            self.profile.hold_score('They bent your mind with the Force to get their way: "'+' '.join(option['line'].split())[:80]+'"')
        elif option['attempt']=='persuade' and passed:
            conviction.start(self,option['line'],context)

    def _handle(self,verb,payload):
        if verb=='configure':
            before=self.profile.snapshot()
            after=self.profile.configure(payload)
            if isinstance(payload,dict):
                if payload.get('tts') is False:
                    self.voice.stop_speaking(after.get('game_client_id') or '')
                budget=self.company.budget if self.company is not None and self.company.budget is not None else (
                    self.settings_page.budget if self.settings_page is not None else None)
                if budget is not None and ('joules_cap' in payload or 'background' in payload):
                    try:
                        budget.member(after['name'],joules_cap=after.get('joules_cap'),background=after.get('background',True))
                    except (ValueError,AttributeError):
                        pass
                ctx=self.state.get('context') or {}
                if self.record is not None or ctx.get('connected'):
                    partner=(ctx.get('leader') or {}).get('name') or 'Their partner'
                    for k,v in payload.items():
                        if k in mod_settings.COMPANION_DEFAULTS and not mod_settings._same_choice(before.get(k),after.get(k)):
                            told=mod_settings.SETTING_NOTED.get((k,after.get(k)))
                            if told:
                                try:
                                    self._memory().append('noted',told.format(name=after['name'],partner=partner),
                                                          how='saw',module=ctx.get('module') or '')
                                except Exception:
                                    pass
            self.epoch+=1
            self._set(last_action='Personality/build settings saved privately.',error='')
        elif verb=='tts_stop':
            self.voice.stop_speaking(self.profile.snapshot().get('game_client_id') or '')
        elif verb=='stt_start':
            prof=self.profile.snapshot()
            self.voice.start_listening(prof.get('game_client_id') or '',prof,source='panel',
                                       partner=self._partner_name(),context=self.state.get('context'))
            self._set(error='',last_action='Listening through your microphone...')
        elif verb=='stt_stop':
            send=bool(payload.get('send',True)) if isinstance(payload,dict) else True
            self.voice.finish_listening(self.profile.snapshot().get('game_client_id') or '',send=send)
            self._set(error='',last_action='Transcribing what you said...')
        elif verb=='stt_cancel':
            self.voice.cancel_listening(self.profile.snapshot().get('game_client_id') or '')
            self._set(error='',last_action='Microphone recording cancelled.')
        elif verb=='jedi_class':
            cid=payload.get('class_id') if isinstance(payload,dict) else payload
            jstate=jedi.clean_state(self.profile.snapshot().get('jedi'))
            if cid in jedi.JEDI_BASE_CLASSES:
                jstate['chosen_class']=cid
                jstate['class_chosen_by']='player'
                msg='Chosen '+jedi.JEDI_BASE_CLASSES[cid][0]+' for their next level.'
            else:
                jstate['chosen_class']=None
                jstate['class_chosen_by']='companion'
                msg='Left their Jedi tradition to their own choice at next level.'
            self.profile.set_jedi_state(jstate)
            self.level_decided=None
            self.last_level_try=float('-inf')
            self._set(error='',last_action=msg)
        elif verb=='mode':
            if payload not in ('off','scripted','player2'):
                raise ValueError('Invalid controller mode.')
            if payload!='off' and self.state['mode']=='off':
                self._seat_must_be_free()   # refused before anything changes: the switch stays off
            self.epoch+=1
            self.explicit_wait=False
            self.area_sweep_ids=set()
            self.area_sweep_active=False
            self.intent=dict(kind='follow' if payload=='scripted' else 'wait',target_id=None,skill=None)
            if payload=='off':
                self._stop_voice()
                self._step_away()
                return
            self._set(mode=payload,error='',last_action='Control mode: '+payload)
            if self.bridge.guest:
                try:
                    self.bridge.guest.cmd('coopcancel')
                except RuntimeError as error:
                    if 'no companion' not in str(error):
                        raise  # their body is not in the world yet: there is nothing to cancel
            elif self.away and self.bridge.host:
                self._come_back()
        elif verb=='autonomy':
            if type(payload) is not bool:
                raise ValueError('Autonomy must be true or false.')
            self._set(autonomy=payload,error='')
        elif verb=='make_in_game':
            # A companion with no character yet is made on the game's own screen, as soon as the game is in play.
            self.make_in_game=bool(payload)
            self._set(error='',last_action='A new companion will be chosen in the game.' if payload else 'A new companion is made on the panel.')
        elif verb=='connect':
            if self.pending:
                raise ValueError('Wait for the current answer before connecting the character.')
            if self.state['mode']=='off':
                # With Player2 off the game can still be started for hosting; the companion stays out of it.
                if self.bridge.host:
                    raise ValueError('Player2 is off, so the seat is left for a friend. Choose Scripted or Player2 '
                                     'to bring your companion in.')
                self.bridge.launch_host()
                self._set(error='',last_action='The game is started for you to host. Player2 is off, so the seat is '
                          'free for a friend; choose Scripted or Player2 and connect to bring your companion in.')
                return
            self._seat_must_be_free()
            self.away=False
            # Where the game stands is looked at before they go in, so that they go in as that point has them: a
            # game back from a crash at its last save must not be joined by who they were hours later.
            if self.bridge.host and getattr(self.bridge,'where_in_journey',lambda:None)():
                self._journey(time.monotonic())
                if not self.profile.snapshot().get('sheet') and self.out_for_journey:
                    self._set(error='',last_action='Nobody travels with you at this point of the journey yet.')
                    return
            existed=bool(self.profile.snapshot()['actual_build'])
            self.bridge.start_chooser=self._starting_choice
            action=self.bridge.join()
            self._set(last_action=action,error='')
            self._note_start(existed)
            if self.bridge.guest:
                self.previous_chat=self.bridge.guest.cmd('coopchat 30').get('output',[])
        elif verb=='chat':
            self._chat(payload)
        elif verb=='create':
            self._create(payload)
        elif verb=='give':
            if not self.bridge.host or not self.bridge.guest:
                raise ValueError('Connect the character first.')
            self._hand(payload)
        elif verb=='equip':
            self._player_equips(payload)
        elif verb=='level':
            self._player_levels(payload)

    def tick(self):
        try:
            verb,payload=self.queue.get_nowait()
        except queue.Empty:
            pass
        else:
            self._handle(verb,payload)
        self._finish()
        self._poll_voice()
        self._answer_waiting()  # what the player said comes before anything the companion starts by itself
        now=time.monotonic()
        self._maybe_thinking_notice(now)
        self._play_clock(now)
        self._heartbeat(now)
        self._maybe_outage(now)
        self._index(now)
        self._write_life(now)
        self._finish_weighing()
        self._finish_post_turn()
        self._told_done()
        self._refusals_done()
        self._life_sides_done()
        self._making_turn(now)
        self._settings_page(now)
        if self.bridge.host and self.bridge.guest and now-self.last_observe>0.5:
            context=self.bridge.observe()
            if self._journey(now):
                # They are someone, or somewhere in their own life, else than a moment ago, and may have stepped out
                # of the game: this look is over, and the next one begins from how things are now.
                self.last_observe=now
                self._set(context=self.bridge.observe() if self.bridge.guest else dict(connected=False),connected=False)
                return
            self._set(context=context,connected=context.get('connected',False))
            self.last_observe=now
            # The companion never holds up an area exit, whatever mode it is in.
            if self.bridge.ready():
                self._set(last_action='Voted ready for the area exit.')
            if self.state['mode']!='off' and not self._in_fight(context) and self.intent['kind']=='attack' and not getattr(self,'explicit_wait',False):
                self.intent=dict(kind='follow',target_id=None,skill=None)
            if self.state['mode']!='off' and self.intent['kind']=='follow' and not self._in_fight(context) and now>=self.heal_after-heal.AGAIN+heal.HOLD:
                self.bridge.follow()  # in a fight they are fighting: walking after their partner would call them off
            self._witness(context)
            interject.tick_interject(self,context,now)
            self._maybe_jedi_sign(context)
            self._spot_bodies(context)
            self._maybe_scout(context,now)
            self._first_look(context,now)
            self._maybe_hint(context,now)
            self._maybe_notice(context,now)
            self._note_return(context)
            self._carry_out_held(context,now)
            self._talk_turn(context)
            self._hold(context,now)
            if self.task and context.get('module') and self.task.get('module') and context['module']!=self.task['module']:
                self._plan_drop()
                self._task_end('they left the area')
            self._watch_attempt(context,now)
            self._plan_tick(context,now)
            self._maybe_stand(now)
            self._maybe_nature(now)
            self._goal_watch(context,now)
            self._maybe_goal(context,now)
            self._maybe_thread(context,now)
            self._maybe_appraise(context,now)
            self._maybe_judge_fight(context,now)
            self._maybe_appraise_again(context,now)
            self._maybe_promise_lapse(now)
            self._maybe_find_out(context,now)
            self._maybe_raise(context,now)
            milestones.watch(self,context,now)
            letters.watch(self,context,now)
            quest_journal.watch(self,context,now)
            legends.watch(self,context,now)
            epilogue.watch(self,context,now)
            banter.watch(self,context,now)
            self._maybe_goal_said(context,now)
            self._maybe_speak_first(context,now)
            self._maybe_ship_talk(context,now)
            self._maybe_diary(context,now)
            self._maybe_party_view(context,now)
            self._maybe_quest(context,now)
            self._maybe_level(context,now)
            self._maybe_introduce(context,now)
            pack_ui.watch(self,context,now)
            self._wear_handed(context)
            self._maybe_gear(now)
            self._maybe_discipline(context,now)
            self._maybe_style(context,now)
            self._fight_mode(context)
            self._fight_used(context)
            self._maybe_force_heal(context,now)
            self._maybe_heal(context,now)
            self._maybe_loyalty(context,now)
            self._watch_duel(context,now)
            self._watch_pazaak(context,now)
            self._maybe_lesson(now)
            self._watch_gift(context)
            self._watch_prep(context)
            stealth.watch(self,context)
            bench.watch(self,context,now)
            trade.watch(self,context,now)
            conviction.watch(self,context)
        if self.bridge.host and not self.bridge.guest and now-self.last_place_look>2 and hasattr(self.bridge,'where_in_journey'):
            # With nobody of theirs in the game it is still asked where it stands, so that a new game begun
            # meanwhile is known for one before anybody joins it.
            self.last_place_look=now
            if self.bridge.where_in_journey():
                self._journey(now)
        if self.bridge.guest and now-self.last_chat>CHAT_LOOK_SECONDS:
            lines=self.bridge.guest.cmd('coopchat 30').get('output',[])
            fresh=new_chat_lines(self.previous_chat,lines)
            self.previous_chat=lines
            self.last_chat=now
            # Engine chat has no stable message IDs. Only host lines are input;
            # own replies cannot feed back into another completion.
            text='\n'.join(player_words(x.partition(': ')[2]) for x in fresh if x.startswith('HostPlayer: '))
            if text and self.state['mode']=='player2':
                if self.company is not None:
                    self.company.join(self.profile.snapshot()['name'],self)
                if self.company is None or self.company.answers_player(self.profile.snapshot()['name'],text):
                    self.unanswered.append(text)
                else:
                    self._overheard(self._partner_name(),text)   # spoken to the other one: theirs to answer
            if self.company is not None and self.state['mode']=='player2':
                self._hear_companions(fresh)
        self._answer_waiting()
        if (self.state['mode']=='player2' and self.state['autonomy'] and not self.pending and not self.unanswered and
            self.state['context'].get('actions_allowed') and now-self.last_think>=30):
            self._chat('[World observation, not a new player command] Choose a useful next intent from the observed state, or keep the current one. Speak only if you have something useful to say.')

    # Duels (duel.py)

    def _watch_duel(self,context,now):
        """A duel they started: the one drawn on is told, the game is asked how it stands, and once one of them has
        yielded (or it has gone on too long) it is ended, and both are given the opening to speak."""
        started=getattr(self.bridge,'last_duel',None)
        if started and not self.duel:
            self.bridge.last_duel=None
            self.duel=dict(started,mine=True,last_look=0.0)
            own=self.profile.snapshot()['name']
            other=self._duel_peer(started['b'],started.get('against'))
            if other is not None:
                other.duel_drawn_on(own,started)
            self._set(last_action='In a duel with '+started['against']+'.')
        duel=self.duel
        if not duel or not duel.get('mine') or now-duel['last_look']<DUEL_LOOK:
            return
        duel['last_look']=now
        try:
            standing=next((d for d in self.bridge.duel_status() if {d.get('a'),d.get('b')}=={duel['a'],duel['b']}),None)
        except (RuntimeError,OSError,ValueError):
            return
        a_side,b_side=(standing or {}).get('first') or {},(standing or {}).get('second') or {}
        low=min(duel['a'],duel['b'])
        own_side,their_side=(a_side,b_side) if duel['a']==low else (b_side,a_side)
        awaken_snap=False
        if duel.get('awaken_trial'):
            o_hp,o_max=own_side.get('hp'),own_side.get('max')
            t_hp,t_max=their_side.get('hp'),their_side.get('max')
            pushed=(type(o_hp) is int and type(o_max) is int and o_max>0 and o_hp<=max(1,int(o_max*0.65))) or (
                    type(t_hp) is int and type(t_max) is int and t_max>0 and t_hp<=max(1,int(t_max*0.65)))
            awaken_snap=pushed or (now-duel['started']>=15)
        too_long=now-duel["started"]>duels.DUEL_SECONDS
        if standing and not (own_side.get('yielded') or their_side.get('yielded') or awaken_snap or too_long):
            bouts.watch_mid_bout(self,duel,own_side,their_side)
            return
        try:
            self.bridge.duel_end(duel['a'],duel['b'])
            if hasattr(self.bridge,'duel_restore'):
                self.bridge.duel_restore(duel)
        except (RuntimeError,OSError,ValueError):
            pass
        own=self.profile.snapshot()['name']
        yielded=own if own_side.get('yielded') else duel['against'] if their_side.get('yielded') else ''
        awoke=jedi.on_duel_awakening(self,duel)
        if awoke:
            self.duel=None
            self.bridge.duel_ended=time.monotonic()
            return
        wager_note=bouts.settle_bout(self,duel,own_name=own,other_name=duel['against'],yielded=yielded,drawn=not yielded)
        self.duel_over(own,duel['against'],yielded,drawn=not yielded,wager_note=wager_note)
        other=self._duel_peer(duel['b'],duel.get('against'))
        if other is not None:
            other.duel_over(other.profile.snapshot()['name'],own,yielded,drawn=not yielded)

    # Gifts (idea 3)

    def _watch_gift(self,context):
        """A thing they just gave: it goes into their record; given to the other companion, that one is told who
        gave it, keeps it in their record, thinks a little better of the giver, and has the opening to say so."""
        given=getattr(self.bridge,'last_gift',None)
        if not given:
            return
        self.bridge.last_gift=None
        own,thing=self.profile.snapshot()['name'],given.get('name') or self._carried_name(given['tpl'])
        self.gear_tick_seen=None
        self.last_bag=float('-inf')
        why=next((t['content'] for t in reversed(self.profile.snapshot()['history']) if t['role']=='assistant'),'')[:200]
        try:
            self._memory().append('noted',own+' gave '+thing+' to '+given['to']+'.',how='saw',people=[given['to']],
                                  module=context.get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        if not given.get('peer'):
            self.profile.passed_over('to_partner',what=thing,how='gave')   # to their partner, not the other companion
        self._set(last_action=own+' gave '+thing+' to '+given['to']+'.')
        other=self._duel_peer(given.get('to_id'),given['to']) if given.get('peer') else None
        if other is not None:
            other.gift_received(own,thing,why)

    def gift_received(self,giver,thing,why=''):
        """The other companion gave them something."""
        own=self.profile.snapshot()['name']
        try:
            self._memory().append('noted',giver+' gave '+own+' '+thing+'.',how='saw',people=[giver],
                                  module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        self.profile.note_gift(giver)   # kept with what is between the two of them, not with their partner
        self.gear_tick_seen=None
        self.last_bag=float('-inf')
        self.peer_waiting.insert(0,'['+giver+' has just given you '+thing+(', saying: "'+why+'"' if why else '')+
                                 '. It is in your pack now. Say what you say to '+giver+', by name.]')
        self._set(last_action=giver+' gave them '+thing+'.')

    # Pazaak (pazaak.py)

    def _watch_pazaak(self,context,now):
        """A game of pazaak they sat down to: on their turn they are asked their move (one small call), the game
        takes it if it is legal, and once it is over it goes into their record and they have the opening to speak."""
        started=getattr(self.bridge,'last_pazaak',None)
        if started and not self.pazaak:
            self.bridge.last_pazaak=None
            self.pazaak=dict(started,calls=0,pending=None,last_look=0.0,moves=0,refused=0,said=0)
            self._set(last_action='At the pazaak table with '+started['partner']+'.')
        game=self.pazaak
        if not game:
            return
        if game['pending'] is not None:
            if not game['pending'][0].done():
                return
            future,state=game['pending']
            game['pending']=None
            try:
                move=future.result()
                command=pazaaks.check_move(move,state)
            except OverBudget as error:
                if getattr(error,'minute',False):
                    # Only the minute was full: the game plays this one turn (its own wait), they are asked again
                    # on the next, and the refused call does not count against the game's calls.
                    game['calls']=max(0,game['calls']-1)
                    game['skipped']=game.get('skipped',0)+1
                    self._set(last_action='The game played one pazaak turn for them: '+str(error)[:100])
                else:
                    self._pazaak_hand_over(game,str(error))
                command=move=None
            except Player2Error as error:
                # Player2 could not answer (seen 2026-11-17: every call turned away upstream). Not a move the table
                # refused. The game plays this turn and they are asked again on the next: a request that got no answer
                # cost nothing, so they keep trying (the owner, 2026-11-17). Three answers in a row that could not be
                # used (each one cost joules) hand the rest of the match to the game.
                game['failed']=game.get('failed',0)+1
                if getattr(error,'answered',False):
                    game['failed_row']=game.get('failed_row',0)+1
                self._set(last_action='Player2 could not be asked for their pazaak move; the game played this turn '
                                      'and they will be asked again: '+str(error)[:100])
                if game.get('failed_row',0)>=3:
                    self._pazaak_hand_over(game,'Player2 gave three answers in a row that could not be used')
                command=move=None
            except Exception as error:
                game['refused']+=1
                self._set(last_action='Their pazaak move was not one the table allows: '+str(error)[:100])
                command=None
                move=None
            if move is not None:
                game['failed_row']=0
            if command:
                # The table as it stands now: a move chosen for a turn the game has since played for them (its own
                # wait ran out), or for a game that has ended, is dropped, never sent onto a different board.
                try:
                    fresh=self.bridge.pazaak_state()
                except (RuntimeError,OSError,ValueError):
                    fresh={}
                if not pazaaks.same_turn(state,fresh):
                    game['stale']=game.get('stale',0)+1
                    game.setdefault('stale_why',[]).append(dict(
                        why='ended' if not fresh.get('active') else 'turn over' if not fresh.get('companionTurn') else 'table changed',
                        fallbacks=(state.get('fallbacks'),fresh.get('fallbacks')),waited=(state.get('waited'),fresh.get('waited'))))
                    self._set(last_action='Their pazaak move came after the game had played that turn for them.')
                    command=None
            took=False
            if command:
                try:
                    took=self.bridge.pazaak_move(command)
                except (RuntimeError,OSError,ValueError) as error:
                    game['stale']=game.get('stale',0)+1
                    self._set(last_action='The table did not take their pazaak move: '+str(error)[:100])
            if took:
                game['moves']+=1
                said=pazaaks.clean_say(move)
                if said:
                    game['said']+=1
                    try:
                        self._say(said)
                    except (RuntimeError,OSError,ValueError,AttributeError):
                        pass
        if now-game['last_look']<pazaaks.PLAY_LOOK:
            return
        game['last_look']=now
        try:
            state=self.bridge.pazaak_state()
        except (RuntimeError,OSError,ValueError):
            return
        if not state.get('active'):
            last=state.get('last') or {}
            self.pazaak=None
            if last:
                self._pazaak_over(game,last)
            return
        if not state.get('companionTurn') or game.get('handed'):
            return
        profile=self.profile.snapshot()
        client=self.client_factory(profile['game_client_id']) if profile['game_client_id'] else None
        if game['calls']>=pazaaks.MOVE_CALLS or self.state['mode']!='player2' or client is None or not hasattr(client,'pazaak_move'):
            self._pazaak_hand_over(game,'no more calls for this game')
            return
        game['calls']+=1
        said='\n'.join(t['role'].replace('assistant','you').replace('user','them')+': '+t['content'] for t in profile['history'][-2:])
        game['pending']=(self.table_executor.submit(client.pazaak_move,profile,state,game['partner'],said),state)

    def _pazaak_hand_over(self,game,why):
        """They cannot play on (out of calls for this game, or of joules): the game's own play takes their side for
        the rest of the match at once, rather than after its wait on each turn."""
        if game.get('handed'):
            return
        game['handed']=why
        try:
            self.bridge.pazaak_builtin()
        except (RuntimeError,OSError,ValueError,AttributeError):
            pass
        self._set(last_action='The game plays the rest of their pazaak match: '+why[:120])

    def _pazaak_over(self,game,last):
        """A game of pazaak is over: it goes into their record, the games add up, and they have the opening to speak."""
        own=self.profile.snapshot()['name']
        partner=game['partner']
        happened=pazaaks.outcome_words(own,partner,last)
        try:
            self._memory().append('noted',happened,how='saw',people=[partner],module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        tally=self.profile.count_game(partner,last.get('result') in ('companion_won','player_forfeited'))
        moved=int(last.get('moved') or 0)
        if moved>0:
            self.profile.passed_over('to_them' if last.get('result') in ('companion_won','player_forfeited') else 'to_partner',
                                     credits=moved,how='pazaak')
        self.pazaak_last=dict(last,moves=game['moves'],calls=game['calls'],refused=game['refused'],said=game['said'],handed=game.get('handed'),
                              skipped=game.get('skipped',0),failed=game.get('failed',0),stale=game.get('stale',0),
                              stale_why=game.get('stale_why',[])[-6:])
        self.peer_waiting.insert(0,pazaaks.over_note(own,partner,last,tally))
        self._set(last_action=happened)

    def _duel_peer(self,body_id,name=None):
        """The other companion in this game whose body that is (or, while their body is away for a moment, who has
        that name), or None: their partner, or nobody's. Seen 2026-11-16: matched by body alone, the one fought was
        never told it was over, and kept nothing of it."""
        if self.company is None:
            return None
        for controller in self.company.controllers():
            if controller is self:
                continue
            if ((controller.state.get('context') or {}).get('own') or {}).get('id')==body_id or (
                    name and controller.profile.snapshot().get('name')==name):
                return controller
        return None

    def duel_drawn_on(self,challenger,started):
        """Another companion has drawn on them: they are in it, and say what they say to it."""
        self.duel=dict(started,mine=False,last_look=0.0)
        tally=(self.profile.snapshot().get('rivals') or {}).get(challenger)
        self.peer_waiting.insert(0,duels.drawn_on_note(challenger,tally))
        self._set(last_action=challenger+' has drawn on them: a duel.')

    def duel_over(self,own,other,yielded,drawn=False,wager_note=''):
        """A duel they were in is over: it goes into their record, they have the opening to speak, and a little after
        they are asked what they take from it."""
        self.duel=None
        self.bridge.duel_ended=time.monotonic()   # a breather before another (engine.DUEL_REST_SECONDS)
        happened=duels.outcome_words(own,other,yielded,drawn)
        try:
            self._memory().append('noted',happened,how='saw',people=[other],module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        won=None if drawn or not yielded else yielded!=own
        try:
            tally=self.profile.count_bout(other,won)    # the rivalry adds up (idea 2)
        except ValueError:
            tally=None
        note=duels.over_note(own,other,yielded,drawn,tally)
        if wager_note and note.endswith(']'):
            note=note[:-1]+wager_note+']'
        self.peer_waiting.insert(0,note)
        self.lesson_due=(time.monotonic()+LESSON_AFTER,happened,other,won)
        self._set(last_action=happened)

    def _maybe_lesson(self,now):
        """What a duel taught them, asked once, a little after it ended (when what was said after it is in the
        conversation too); kept on their sheet for the rest of the journey."""
        if self.lesson_pending and self.lesson_pending[0].done():
            future,against,won=self.lesson_pending
            self.lesson_pending=None
            try:
                got=future.result()
                kept=self.profile.add_lesson(got['lesson'],got['about'],against,won)
                self._set(last_action='They took something from the duel: '+kept['lesson'])
                # What it taught them may change how they fight: they are asked again (idea 1, approved 2026-11-16).
                self.style_stamp='after a lesson'
                self.style_tried=float('-inf')
                self.style_after_lesson=kept
            except Exception as error:
                self._set(last_action='No lesson was taken from the duel: '+str(error)[:120])
        due=self.lesson_due
        if not due or now<due[0] or self.lesson_pending or self.state['mode']!='player2':
            return
        self.lesson_due=None
        profile=self.profile.snapshot()
        client=self.client_factory(profile['game_client_id'])
        if not hasattr(client,'duel_lesson'):
            return
        said='\n'.join(t['role'].replace('assistant','you').replace('user','them')+': '+t['content'] for t in profile['history'][-4:])
        self.lesson_pending=(self.life_executor.submit(self._evidenced,client.duel_lesson,profile,due[1],due[1],said),due[2],due[3])

    def _say(self,text,*,delivery='',inner=None):
        """Says it aloud through their character. Another companion in this program is given the whole of it with the
        first chat line, never the halves of a long one (seen 2026-11-17: the other answered half a sentence, "Unless
        what, Dessa? You can't leave a sentence half-stitched.")."""
        self._speak_aloud(text,delivery=delivery,inner=inner)
        company=getattr(self,'company',None)
        own=self.profile.snapshot()['name'] if company is not None else ''
        return say(self.bridge.guest,text,heard=(lambda lines: company.spoke(own,lines)) if company is not None else None)

    def _partner_name(self):
        ctx=self.state.get('context') or {}
        name=' '.join(str((ctx.get('leader') or {}).get('name') or '').split())[:40]
        if not name:
            place=getattr(self.bridge,'last_place',None)
            if isinstance(place,dict):
                name=' '.join(str(place.get('player') or '').split())[:40]
        if name:
            self._known_partner=name
            return name
        return getattr(self,'_known_partner','') or 'your partner'

    def _overheard(self,speaker,words):
        """Something said aloud near them that was not said to them: it goes into their record as heard."""
        try:
            self._memory().append('conversation',speaker+' said: "'+' '.join(words.split())[:500]+'"',how='heard',people=[speaker],
                                  module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _hear_companions(self,fresh):
        """What the other companion said aloud: heard and kept; answered when it was said to them by name (company.py
        says when, so that the two of them cannot talk on and on between themselves)."""
        own=self.profile.snapshot()['name']
        self.company.join(own,self)
        for line in fresh:
            speaker,found,words=line.partition(': ')
            if not found or speaker not in self.company.others(own) or not words.strip():
                continue
            words=self.company.whole(speaker,words)
            if words is None:
                continue   # the rest of a line already heard whole
            self._overheard(speaker,words)
            if self.company.answers_peer(own,speaker,words):
                self.peer_waiting.append('['+speaker+', who travels with you and your partner, says to you: "'+
                                         player_words(' '.join(words.split())[:500])+'"]')

    def _answer_waiting(self):
        """Answer what the player has said, as soon as nothing else is being thought over."""
        if self.state['mode']!='player2':
            self.unanswered=[]
            return
        if self.unanswered and not self.pending:
            text=chr(10).join(self.unanswered)[:2000]
            self.unanswered=[]
            if self.talk and self.talk.get('phase')=='typing':
                self.talk=dict(phase='answering')
                self._chat(text,talk=dict(note='',pick=False))
            else:
                self._chat(text)
        elif self.peer_waiting and not self.pending:
            # What the other companion said to them, by name: answered when nothing of the player's is waiting.
            self._chat(self.peer_waiting.pop(0))
            self.peer_waiting=self.peer_waiting[-2:]

    def _maybe_outage(self,now):
        """Tell the player, as the game's own notice, when the model service is not answering and what to do, and
        when it answers again (outage.py)."""
        if self.state['mode']!='player2' or not getattr(self.bridge,'host',None):
            return
        line=self.outage.line(now)
        show=getattr(self.bridge,'hint',None)
        if not line or show is None or not self._notice_seen():
            return
        if show(line,16):
            self.outage.shown(line,now)
            self.notice_after=max(getattr(self,'notice_after',0),now+16)
            self._set(last_action='Told the player: '+line)

    def _notice_seen(self):
        """Whether a notice shown now would be seen: the game is being played, not paused, in a conversation or a
        film, which cover the notice bar (seen in a hidden game, 2026-11-22). Read from the last look when the companion
        is in the game, else asked of the host."""
        context=self.state.get('context') or {}
        if getattr(self.bridge,'guest',None) and 'actions_allowed' in context:
            return bool(context['actions_allowed'])
        try:
            host=self.bridge.host.state('dumpstate 1')
        except (RuntimeError,AttributeError,ValueError,TypeError):
            return False
        return (host.get('screen')=='in_game' and not host.get('paused') and not host.get('conversation')
                and not host.get('movie'))

    def _heartbeat(self,now):
        """Ping Player2 every 60 s while Player2 mode is on, off the game-control loop."""
        if self.health_pending and self.health_pending.done():
            future,self.health_pending=self.health_pending,None
            try:
                said=future.result()
                self._set(player2=said if said.startswith('OpenRouter') else 'Player2 app '+said+' reachable.')
                self.outage.reachable()
            except Exception as error:
                self._set(player2=str(error))
                if isinstance(error,Player2Error):
                    self.outage.failed(error)
        if self.state['mode']!='player2' or self.health_pending or now-self.last_health<60:
            return
        game_id=self.profile.snapshot()['game_client_id']
        if not game_id:
            self._set(player2='No Game Client ID saved.')
            return
        self.last_health=now
        self.health_pending=self.health_executor.submit(lambda:self.client_factory(game_id).health())

    # Jedi sensitivity & training arc (jedi.py / KCP-67)

    def _maybe_jedi_sign(self,context):
        """Record rare unlabelled sign moments for Force-sensitive companions only (never mentions Force/Jedi)."""
        prof=self.profile.snapshot()
        if not prof.get('sheet') or jedi.companion_has_jedi_class(context.get('own_sheet')):
            self.jedi_was_fighting=bool(context.get('fighting'))
            return
        fighting_now=bool(context.get('fighting'))
        just_fought=self.jedi_was_fighting and not fighting_now
        self.jedi_was_fighting=fighting_now
        is_sens=self.profile.jedi_sensitive(rng=self.jedi_rng,sensitive=self.life_roll)
        if not is_sens:
            return
        seen_signs,last_played=self.profile.jedi_sign_state()
        played=int(float(prof.get('played') or 0))
        mod=str(context.get('module') or '')
        sign,skey=jedi.maybe_sign(True,seen_signs,'arrival',played=played,last_sign_played=last_played,module=mod)
        if not sign and just_fought:
            own=context.get('own') or {}
            hp,mhp=own.get('hp'),own.get('maxhp')
            if type(hp) is int and type(mhp) is int and mhp>0 and 0<hp<=max(1,int(mhp*0.25)):
                sign,skey=jedi.maybe_sign(True,seen_signs,'near_death',played=played,last_sign_played=last_played,module=mod)
        if sign and skey:
            self.profile.note_jedi_sign(skey)
            try:
                self._memory().append('noted',sign,how='lived',module=mod)
            except Exception:
                pass

    def _start_jedi_lesson(self,context):
        """Start a conversation-screen Force test or lesson."""
        if self.pending:
            return
        prof=self.profile.snapshot()
        place=getattr(self.bridge,'last_place',None) or {}
        own=context.get('own_sheet')
        if not jedi.can_offer_lesson(prof,own,place):
            self._talk_over()
            return
        _,line=jedi.lesson_row(prof)
        partner=self._partner_name()
        teacher=jedi.player_jedi_level(place)
        client=self.client_factory(prof['game_client_id']) if prof.get('game_client_id') else None

        def ask():
            if client is not None and hasattr(client,'jedi_lesson'):
                return client.jedi_lesson(prof,own=own,partner=partner,teacher_jedi_level=teacher)
            trust=int(((prof.get('bond') or {}).get('trust')) if isinstance(prof.get('bond'),dict) else 25)
            willing=trust>=jedi.HARD_REFUSE_TRUST
            return dict(willing=willing,
                        reply='All right. Show me what to listen for.' if willing else 'Not a chance. Stay out of my head.',
                        thought='')

        self.talk=dict(phase='answering')
        future=self.executor.submit(ask)
        self.pending=(future,self.epoch,('jedi_lesson',dict(line=line,context=dict(context))))
        self.last_think=time.monotonic()
        self._set(busy=True,error='',last_action='Testing whether they can feel the Force.')

    def _finish_jedi_lesson(self,future,epoch,meta):
        if epoch!=self.epoch or self.state['mode']!='player2':
            self._talk_over()
            return
        try:
            ans=future.result()
        except Exception as error:
            self._talk_over()
            self._set(last_action='The Force lesson could not be completed: '+str(error)[:120])
            return
        prof=self.profile.snapshot()
        ctx=meta.get('context') or self.state.get('context') or {}
        own=ctx.get('own_sheet') or (self.state.get('context') or {}).get('own_sheet')
        place=getattr(self.bridge,'last_place',None) or {}
        is_sens=self.profile.jedi_sensitive(rng=self.jedi_rng,sensitive=self.life_roll)
        new_state,outcome=jedi.resolve_lesson(
            prof.get('jedi'),
            willing=bool(ans.get('willing')),
            is_sensitive=is_sens,
            level=jedi.companion_level(own,prof),
            wisdom_score=jedi.wisdom_score_of(own),
            teacher_jedi_level=jedi.player_jedi_level(place),
            rng=self.jedi_rng,
        )
        self.profile.set_jedi_state(new_state)
        inner=dict(thought=ans['thought'],landed='unmoved',trust='same') if ans.get('thought') else None
        self.profile.record_turn(meta.get('line') or jedi.LESSON_SAID,ans['reply'],[],None,inner,where=self._where())
        screen_note,rec_note,bar_note=jedi.outcome_lines(prof['name'],self._partner_name(),outcome)
        try:
            self._memory().append('noted',rec_note,how='saw',module=ctx.get('module') or '')
        except Exception:
            pass
        self._tell(bar_note)
        self._set(last_action=rec_note,error='')
        shown=ans['reply']+(' '+screen_note if screen_note else '')
        last_opts=(getattr(self,'talk_last',None) or ('',[]))[1]
        if self.talk and self.talk.get('phase')=='answering' and self._show_exchange(shown,last_opts,inner=inner,spoken=ans['reply']):
            return
        if self.bridge.guest:
            self._say(shown,inner=inner)

    # Safe-hub parting ways & Past Companions Gallery (retire.py / F8)

    def _start_part_ways(self,context):
        """Begin confirmed safe-hub parting ways on the worker pool without blocking `tick()`."""
        self.talk=None
        self.talk_last=None
        self.recent_talk_labels=[]
        if hasattr(self.bridge,'talk_close'):
            try:
                self.bridge.talk_close()
            except Exception:
                pass
        if self.pending:
            return
        prof=self.profile.snapshot()
        place=getattr(self.bridge,'last_place',None) or {}
        if not retire.can_part_ways(prof,context,place):
            self._set(last_action='You can only part ways in a safe port or aboard the Ebon Hawk, out of combat.')
            return
        partner=self._partner_name()
        _,place_name=self._where()
        client=self.client_factory(prof['game_client_id']) if prof.get('game_client_id') else None

        def ask():
            fwell=None
            if self.state['mode']=='player2' and client is not None and hasattr(client,'part_ways_farewell'):
                try:
                    fwell=client.part_ways_farewell(prof,partner=partner,place_name=place_name)
                except Exception:
                    fwell=None
            if not fwell:
                fwell=retire.fallback_farewell(prof,partner=partner,place_name=place_name)
            note=None
            if 'farewell' not in (prof.get('letters_sent') or ()):
                if self.state['mode']=='player2' and client is not None and hasattr(client,'write_letter'):
                    try:
                        note=client.write_letter(prof,partner=partner,occasion=letters.farewell_occasion(partner))
                    except Exception:
                        note=None
                if note is None:
                    note=letters.fallback_letter(prof,'farewell',partner=partner)
            return dict(farewell=fwell,letter=note)

        future=self.executor.submit(ask)
        self.pending=(future,self.epoch,('part_ways',dict(context=dict(context or {}),place=dict(place or {}))))
        self.last_think=time.monotonic()
        self._set(busy=True,error='',last_action='Parting ways with '+prof['name']+'...')

    def _finish_part_ways(self,future,epoch,meta):
        if epoch!=self.epoch:
            return
        try:
            res_pw=future.result()
        except Exception:
            res_pw=None
        if isinstance(res_pw,dict):
            farewell=res_pw.get('farewell') or retire.fallback_farewell(self.profile.snapshot(),partner=self._partner_name())
            farewell_note=res_pw.get('letter')
        else:
            farewell=res_pw or retire.fallback_farewell(self.profile.snapshot(),partner=self._partner_name())
            farewell_note=None
        prof=self.profile.snapshot()
        if not prof.get('sheet'):
            return
        cur_ctx=self.state.get('context') or meta.get('context') or {}
        place=getattr(self.bridge,'last_place',None) or meta.get('place') or {}
        if cur_ctx.get('fighting'):
            self._set(last_action='Cannot part ways while a fight is under way.')
            return
        old_name=prof['name']
        own_sheet=cur_ctx.get('own_sheet') or getattr(self.bridge,'own_sheet',None) or self.own_seen
        if farewell_note and getattr(self.bridge,'host',None) and hasattr(self.bridge,'write_datapad'):
            try:
                letters.deliver_letter(self,'farewell',farewell_note,module=cur_ctx.get('module') or '')
            except Exception:
                pass
        if farewell and self.bridge.guest:
            try:
                self._say(farewell)
            except Exception:
                pass
        returned_items=[]
        if self.bridge.guest and hasattr(self.bridge,'hand_back'):
            try:
                gear=self.bridge.gear() or self.state.get('gear') or {}
            except Exception:
                gear=self.state.get('gear') or {}
            self.armed_after=max(getattr(self,'armed_after',0),time.monotonic()+HAND_BACK_SECONDS)
            for item in retire.loaned_items_to_return(prof,gear):
                try:
                    self.bridge.hand_back(item['tpl'])
                    returned_items.append(item['name'])
                except Exception:
                    pass
        try:
            remember_past(self.profile.path.parent,prof['sheet'])
        except Exception:
            pass
        retire.archive_companion(
            self.profile.path.parent,
            prof,
            own_sheet=own_sheet,
            place=place,
            context=cur_ctx,
            farewell=farewell,
            returned_items=returned_items,
            epilogue_data=getattr(self,'_latest_epilogue',None),
        )
        self._quest_journal_stamp=None
        self._epilogue_staged_for=None
        self._latest_epilogue=None
        if hasattr(self.bridge,'talk_close'):
            try:
                self.bridge.talk_close()
            except Exception:
                pass
        self.bridge.leave()
        if hasattr(self.bridge,'forget_seat'):
            self.bridge.forget_seat(old_name)
        bfile=self._body_file(old_name)
        if bfile is not None and bfile.exists():
            try:
                retire.rename_archived(bfile,'retired')
            except OSError:
                pass
        if self.company is not None:
            self.company.depart(old_name)
        self._retire_memory()
        self._archive_timeline()
        self.profile.restore(None)
        self._journey_reset()
        self.making=None
        self.out_for_journey=False
        self.talk_marked=False
        self.talk_client_id=None
        pack_ui.reset(self)
        self.jedi_convo_seq=0
        self.talk_seen=0
        self.hinted=False
        self.level_done=None
        self.level_decided=None
        self.gear_considered=None
        self.gear_tick_seen=None
        self.own_seen=None
        self.body_seen=None
        self.scout_state=scout.new_state()
        self._sync_host_journey_mark(departed_name=old_name)
        self.make_in_game=True
        self.last_making=time.monotonic()
        summary=retire.parted_summary(old_name,returned_items)
        self._set(
            connected=False,
            gear=None,
            level_options=None,
            context=dict(connected=False),
            memory='Nothing remembered yet.',
            error='',
            last_action=summary,
        )
        self._tell(f'You and {old_name} parted ways.')

    def run(self):
        while not self.stop_event.wait(0.15):
            try:
                self.tick()
            except Exception as error:
                self._set(error=str(error),autonomy=False)
                # Failure must not be replaced by invented AI dialogue.
        self.bridge.close()
        self.executor.shutdown(wait=False,cancel_futures=True)
        self.health_executor.shutdown(wait=False,cancel_futures=True)
        self.memory_executor.shutdown(wait=False,cancel_futures=True)
        self.early_executor.shutdown(wait=False,cancel_futures=True)
        self.held_executor.shutdown(wait=False,cancel_futures=True)
        self.table_executor.shutdown(wait=False,cancel_futures=True)
        self.voice.close(self.profile.snapshot().get('game_client_id') or '')
        self.close_memory()

    def stop(self):
        self.stop_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout=12)
        if self.settings_page is not None and self.bridge.host:
            self.settings_page.close()   # the Companions button goes with the program
