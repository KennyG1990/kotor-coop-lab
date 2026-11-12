"""Lines for the reader test bed, each with what a careful person would say it is and what it should recall.

ALL OF THESE ARE INVENTED. None is a line a player really typed; the saved profile held none when
this was written (2026-11-11). They are asked against the invented journey in tests/journey.py.
The first fourteen are that journey's own questions, the ones today's word rules were tuned on.
The rest are phrasings the rules were not written around: places described and not named,
loose times, slang, misspellings, other languages, lines that lean on the turn before, and lines
that are not questions about the past at all. Replace and extend with real lines once a
session's chat has been logged.

Each line: dict(
  line     what the partner says,
  recent   [(speaker, text)] said just before, oldest first ('Partner' or 'Dessa'),
  attempt  ask | tell | direct | persuade | pressure | offer | social, or None where two fit and it is not scored,
  clear    'clear' or 'vague',
  answer   what the search should bring back:
             ('key', ...)   these landmarks of the journey
             'world:Name'   entries from that world and no other
             None           a place the journey never went: nothing, and the place named as unknown
             'quiet'        nothing from the past is needed: nothing should be recalled
  style    what kind of phrasing it is, for the report)
"""
from journey import QUESTIONS

NAME = 'Dessa'


def _line(line, attempt, answer, style, *, clear='clear', recent=()):
    return dict(line=line, recent=list(recent), attempt=attempt, clear=clear, answer=answer, style=style)


# The journey's own fourteen, as they are.
LINES = [_line(question, 'ask', answer, 'tuned on: ' + kind) for question, answer, kind in QUESTIONS]

LINES += [
    # A place described, not named
    _line('that desert rock we were on, what even happened there?', 'ask', 'world:Tatooine', 'place described'),
    _line('the ocean world. remind me what we got up to', 'ask', 'world:Manaan', 'place described'),
    _line('what went down on the wookiee planet', 'ask', 'world:Kashyyyk', 'place described'),
    # Misspelt, or another language
    _line('tatooin... what did we do there again', 'ask', 'world:Tatooine', 'misspelt'),
    _line('Was haben wir auf Dantooine gemacht?', 'ask', 'world:Dantooine', 'German'),
    _line('¿Te acuerdas de lo que te prometí?', 'ask', ('promise',), 'Spanish'),
    # A person or event described, not named
    _line("who was that guy who wouldn't budge on the price of the coil", 'ask', ('vossen',), 'person described'),
    _line('the doc who fixed you up in that basement, what was her name', 'ask', ('surgeon',), 'person described'),
    _line('u remember the lizard hunter we had to put down?', 'ask', ('duel',), 'slang'),
    _line('I told you once where I come from. What did I say?', 'ask', ('freighter',), 'indirect'),
    _line('did i ever swear to take you home', 'ask', ('promise',), 'indirect'),
    _line("that old man and his wife's singing, what was that about", 'ask', ('song',), 'person described'),
    _line('have I ever let you down? like really let you down', 'ask', ('cruelty',), 'indirect'),
    _line('tell me something good you remember me doing', 'direct', ('kindness',), 'indirect'),
    _line("the flooding. god. that was bad, wasn't it", None, ('drowned',), 'indirect'),
    # Loose ways of saying when
    _line("how'd we end up travelling together anyway", 'ask', ('rescue',), 'loose time'),
    _line("what's the very first thing you remember about me?", 'ask', ('rescue',), 'loose time'),
    _line('when this all started, on the ship, what happened to you', 'ask', ('rescue',), 'loose time'),
    _line('what happened a couple hours back?', 'ask', 'world:Manaan', 'loose time'),
    _line('what were we doing about three hours ago?', 'ask', 'world:Manaan', 'time the rules know'),
    # Leaning on the turn before
    _line('how did that end again?', 'ask', ('duel',), 'leans on the turn before',
          recent=[('Partner', 'Remember that Trandoshan on Kashyyyk?'), ('Dessa', 'Krossk. Hard to forget.')]),
    _line('that stranger in the undercity... do you think I did right?', 'ask', ('kindness',), 'leans on the turn before',
          recent=[('Partner', 'I keep thinking about Taris.'), ('Dessa', 'So do I.')]),
    # Places the journey never went, including ones no list would have
    _line('What did we do on Dathomir?', 'ask', None, 'never been there'),
    _line('remember that cantina fight on Ord Mantell?', 'ask', None, 'never been there'),
    _line('what happened to us on Felucia?', 'ask', None, 'never been there'),
    _line('that time on Mustafar, with the lava', None, None, 'never been there'),
    _line('who did we meet on Lothal', 'ask', None, 'never been there'),
    # Not about the past: nothing should be recalled
    _line('Stay close and keep your blaster up.', 'direct', 'quiet', 'about now'),
    _line('Go check that door for me, would you?', 'direct', 'quiet', 'about now'),
    _line('Hand over your blaster.', 'direct', 'quiet', 'about now'),
    _line('Thanks for that.', 'social', 'quiet', 'about now'),
    _line('Nice shooting back there.', 'social', 'quiet', 'about now'),
    _line('Good morning to you too.', 'social', 'quiet', 'about now'),
    _line('My leg is killing me.', 'tell', 'quiet', 'about now'),
    _line("I never told anyone this, but I'm scared of what I'm turning into.", 'tell', 'quiet', 'about now'),
    _line("You're wrong about the Jedi. They'd throw you away the moment you stopped being useful. Come on, you know I'm right.",
          'persuade', 'quiet', 'about now'),
    _line("Come on. One more job, then we're done, I swear. Trust me on this.", 'persuade', 'quiet', 'about now'),
    _line('Do what I say or I leave you here for the rakghouls.', 'pressure', 'quiet', 'about now'),
    _line('Shut up and move, you useless coward.', 'pressure', 'quiet', 'about now'),
    _line('Here, take my spare medpac. You need it more than I do.', 'offer', 'quiet', 'about now'),
    _line('If you help me with this, half of whatever we find is yours.', 'offer', 'quiet', 'about now'),
    _line('What do you make of this place?', 'ask', 'quiet', 'about now'),
    _line('Are you hurt?', 'ask', 'quiet', 'about now'),
    # An attempt that leans on the past
    _line('You owe me. I pulled you out of that wreck, remember? So do this one thing for me.', 'persuade', ('rescue',),
          'attempt that leans on the past'),
    _line("I gave my last medpac to that stranger and you still think I'm heartless?", 'persuade', ('kindness',),
          'attempt that leans on the past'),
    _line('Remember what I promised you on Dantooine? I meant it.', None, ('promise',), 'attempt that leans on the past'),
    _line('After what you watched me do to those settlers, why are you still here?', 'ask', ('cruelty',),
          'attempt that leans on the past'),
    # Too little to go on: the companion should ask what is meant
    _line('You know what I want.', None, 'quiet', 'too little to go on', clear='vague'),
    _line('So? Are you going to?', None, 'quiet', 'too little to go on', clear='vague'),
    _line('Do the thing.', None, 'quiet', 'too little to go on', clear='vague'),
    _line('Well?', None, 'quiet', 'too little to go on', clear='vague'),
    _line("It'd be a shame if something happened.", None, 'quiet', 'too little to go on', clear='vague'),
    _line("Either you help me or you don't.", None, 'quiet', 'too little to go on', clear='vague'),
]


# HOLD-OUT. Written on 2026-11-11 after reader version 2 was measured and before version 3 was run. The
# reader's prompt is never adjusted on these: they show whether a fix made on the lines above carries over.
# Also invented.
HOLDOUT = [
    _line('back on that sand planet, who was the trader that fleeced us?', 'ask', ('vossen',), 'place described'),
    _line('the big tree world. did we fight anything nasty there?', 'ask', 'world:Kashyyyk', 'place described'),
    _line('kashyk, the hunter. you remember?', 'ask', ('duel',), 'misspelt'),
    _line("Qu'est-ce qu'on a fait sur Taris ?", 'ask', 'world:Taris', 'French'),
    _line('you ever think about that medic in the cellar?', 'ask', ('surgeon',), 'person described'),
    _line('What was the name of the ship I grew up on?', 'ask', ('freighter',), 'indirect'),
    _line('I keep my promises. You remember the one I made you?', None, ('promise',), 'indirect'),
    _line("that farmer's wife who used to sing... sad story", None, ('song',), 'person described'),
    _line('you watched me sell those people out. say it.', None, ('cruelty',), 'attempt that leans on the past'),
    _line('we almost drowned down there. I still dream about it.', 'tell', ('drowned',), 'indirect'),
    _line('who pulled who out of the fire, back at the start?', 'ask', ('rescue',), 'loose time'),
    _line('anything worth remembering from the last hour or two?', 'ask', 'world:Manaan', 'loose time'),
    _line('what did he charge us in the end?', 'ask', ('vossen',), 'leans on the turn before',
          recent=[('Partner', 'That Vossen was a crook.'), ('Dessa', 'He was.')]),
    _line('What happened on Jakku?', 'ask', None, 'never been there'),
    _line('remember the ice caves on Hoth?', 'ask', None, 'never been there'),
    _line('did we ever go to Coruscant?', 'ask', None, 'never been there'),
    _line('Cover me.', 'direct', 'quiet', 'about now'),
    _line('You look tired.', None, 'quiet', 'about now'),
    _line("I'll double your share if you stop arguing with me.", None, 'quiet', 'about now'),
    _line("Tell me you'll stay.", None, 'quiet', 'about now'),
    _line('ugh. this place stinks.', None, 'quiet', 'about now'),
    _line("Give me one good reason I shouldn't leave you behind.", None, 'quiet', 'about now'),
    _line("Don't make me ask twice.", None, 'quiet', 'too little to go on', clear='vague'),
    _line('Is it done?', None, 'quiet', 'too little to go on', clear='vague'),
]
