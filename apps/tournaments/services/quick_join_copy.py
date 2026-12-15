"""Quick Join wording: Bangla first, English on request. Game terms (User ID, Konami ID) stay as the game shows them."""
from django.conf import settings

LANGS = ('bn', 'en')

_EN = {
    'title_join': 'Join {name}', 'title_dead': 'Link not working', 'other_lang': 'বাংলা',
    'free': 'Free', 'solo': 'Solo', 'duo_kind': 'Duo (2 players)', 'teams': 'Teams', 'date_soon': 'Date soon',
    'spots': 'spots', 'pairs': 'pairs', 'progress': 'Progress', 'step': 'Step', 'of': 'of',
    's_signin': 'Sign in', 's_join': 'Game ID', 's_done': 'Joined',
    'email_title': 'Join the tournament',
    'email_lead': 'We email you a 6-digit code. No password. New here? Your account is made for you.',
    'google_lead': 'No password. New here? Your account is made for you.', 'google': 'Continue with Google',
    'keep': 'Keep me signed in on this device for {days} days', 'or_code': 'or get an email code', 'email': 'Email',
    'send_code': 'Send code', 'sending': 'Sending…', 'google_browser': 'Google works in your browser',
    'open_chrome': 'Open in Chrome', 'browser_fallback': 'If the browser does not open, copy the link and paste it in your browser.',
    'google_retry': 'Sign-in was interrupted. Open this same link in Chrome or Safari and try Google again, or use an email code.',
    'ios_help': 'Tap ••• or the compass icon, then “Open in Safari”', 'android_help': 'Tap ⋮ at the top, then “Open in browser”',
    'copy': 'Copy', 'copied': 'Copied', 'copy_link': 'Copy link',
    'code_title': 'Enter the code', 'sent_to': 'Sent to', 'check_spam': 'Not there? Check spam.', 'open_app': 'Open',
    'code_label': '6-digit code', 'code_help': 'Paste the whole code, or type it. It works for 10 minutes.',
    'verify': 'Verify', 'checking': 'Checking…', 'new_code': 'New code', 'change_email': 'Change email',
    'code_sent': 'New code sent.',
    'join_title': 'Your {game} details', 'join_lead': 'So your opponent and the organizer can find you in the game.',
    'joining_pair': 'You are joining', 'joining_pair_tail': 'as a duo. Add your game ID to lock in the pair.',
    'self_note': 'No Game Passport needed. Used only for this tournament and not verified.',
    'from_passport': 'From your Game Passport', 'in_game_name': 'In-game name', 'choose': 'Choose',
    'add_messenger': 'Add your Messenger name', 'messenger': 'Messenger name', 'optional': 'optional',
    'organizers_only': 'Only organizers see this.',
    'full_note': 'This event is full. You will join the waitlist and move up if a place opens. Nothing is charged.',
    'duo_legend': 'This is a 2-player tournament', 'have_partner': 'I have a partner',
    'have_partner_help': 'You get a link to send. The pair is entered when they open it.', 'need_partner': 'I need a partner',
    'need_partner_help': 'The organizer will pair you with another player.',
    'agree_pre': 'I agree to the', 'rules': 'tournament rules', 'agree_post': '',
    'continue': 'Continue', 'join_wait': 'Join the waitlist', 'join': 'Join tournament', 'joining': 'Joining…',
    'not_you': 'Not you?', 'signed_in_as': 'Signed in as',
    'invite_title': 'Send this to your partner',
    'invite_lead': "When they open it and add their game ID, you're both in. The link works for {days} days.",
    'invite_link': 'Invite link', 'copy_invite': 'Copy invite link', 'whatsapp': 'Send on WhatsApp',
    'invite_help': 'For Messenger, copy the link and paste it in the chat. Come back to this page any time to get the link again.',
    'player': 'Player', 'starts': 'Starts', 'soon': 'Soon', 'status': 'Status', 'open_hub': 'Open my hub',
    'st_confirmed': 'Confirmed', 'st_waitlisted': 'Waitlist', 'st_pending': 'Awaiting approval',
    'done_confirmed': "You're in", 'done_confirmed_body': 'Your spot is confirmed.',
    'done_waitlisted': 'Waitlist #{n}', 'done_waitlisted_body': 'All spots are full. If someone drops out, you move up automatically.',
    'done_pending': 'Registered', 'done_pending_body': 'The organizer will confirm your spot.',
    'done_other': 'Your registration', 'done_other_body': 'Status: {status}',
    'next': 'What happens next', 'next_approve': 'The organizer approves your entry',
    'next_checkin': 'Check in from your hub before the start', 'next_match': 'Your group and match times appear in your hub',
    'full_title': 'Event and waitlist are full',
    'full_body': 'Every place and every waitlist place is taken. Check the tournament page in case a place opens.',
    'closed_title': 'Registration closed', 'closed_body': "This tournament isn't taking new players right now.",
    'tournament_page': 'Tournament page', 'dead_title': "This link doesn't work",
    'dead_body': 'It was turned off or has expired. Ask the organizer for a new one.', 'browse': 'Browse tournaments',
    'details': 'Details & rules', 'password': 'Sign in with password',
    'offline': 'You are offline. Check your connection, then try again.',
    'add_details': 'Add optional details', 'find_it': 'Where to find it',
    'menu_note': 'Menu names can differ by game version and language.',
    # errors
    'email_typo': 'This email looks mistyped, so the code would never arrive. Did you mean {hint}? Fix it and try again.',
    'email_invalid': 'Enter a valid email address.', 'email_failed': "We couldn't send the code. Try again in a minute.",
    'account_blocked': "The account for this email can't sign in right now. Please contact support.",
    'throttled': 'Too many attempts. Try again in {minutes} min.',
    'too_soon': 'A code was just sent. Give it a moment, then ask again.',
    'code_invalid': "That code isn't right. Check it and try again.", 'code_expired': 'That code has expired. Get a new one.',
    'code_locked': 'Too many wrong tries. Get a new code.',
    'identity_in_use': 'This game ID is linked to another account. Ask the organizer for help.',
    'passport_cooldown': "You removed your game ID for this game recently, so it can't be added again yet. "
                         'Ask the organizer for help.',
    'field_required': 'Required', 'bad_choice': 'Pick one from the list.',
    'consent': 'Tick the box to agree to the rules.',
    'invite_invalid': 'This partner link is not valid any more. Ask your partner for a new one.',
    'invite_used': 'Your partner is already entered with someone else.',
    'self_invite': "That's your own link. Send it to your partner.", 'already_in': "You're already entered in this tournament.",
    'waitlist_confirm': 'This event just filled up, so you have not been entered. Choose "Join the waitlist" if you want '
                        'a waitlist place.',
    'partner_waitlist': 'This event filled up after your partner made this link, so neither of you was entered. Ask your '
                        'partner to send a new link if you both want the waitlist.',
    'generic': "We couldn't register you. Try again.",
}

_BN = {
    'title_join': '{name}: যোগ দিন', 'title_dead': 'লিংকটি কাজ করছে না', 'other_lang': 'English',
    'free': 'ফ্রি', 'solo': 'সিঙ্গেল', 'duo_kind': 'ডুও (২ জন)', 'teams': 'টিম', 'date_soon': 'তারিখ শিগগিরই',
    'spots': 'জায়গা', 'pairs': 'জুটি', 'progress': 'অগ্রগতি', 'step': 'ধাপ', 'of': '/',
    's_signin': 'সাইন ইন', 's_join': 'গেম আইডি', 's_done': 'সম্পন্ন',
    'email_title': 'টুর্নামেন্টে যোগ দিন',
    'email_lead': 'ইমেইলে ৬ সংখ্যার কোড পাঠাব। পাসওয়ার্ড লাগবে না। নতুন হলে অ্যাকাউন্ট নিজে থেকেই তৈরি হবে।',
    'google_lead': 'পাসওয়ার্ড লাগবে না। নতুন হলে অ্যাকাউন্ট নিজে থেকেই তৈরি হবে।', 'google': 'Google দিয়ে চালিয়ে যান',
    'keep': 'এই ডিভাইসে {days} দিন সাইন ইন রাখুন', 'or_code': 'অথবা ইমেইলে কোড নিন', 'email': 'ইমেইল',
    'send_code': 'কোড পাঠান', 'sending': 'পাঠানো হচ্ছে…', 'google_browser': 'Google আপনার ব্রাউজারে কাজ করে',
    'open_chrome': 'Chrome-এ খুলুন', 'browser_fallback': 'ব্রাউজার না খুললে লিংক কপি করে সেখানে খুলুন।',
    'google_retry': 'সাইন ইন সম্পন্ন হয়নি। এই লিংকটি Chrome বা Safari-তে খুলে আবার Google দিয়ে চেষ্টা করুন অথবা ইমেইল কোড ব্যবহার করুন।',
    'ios_help': '••• বা কম্পাস আইকনে চাপ দিয়ে “Open in Safari” বেছে নিন',
    'android_help': 'উপরের ⋮ চেপে “Open in browser” বেছে নিন',
    'copy': 'কপি', 'copied': 'কপি হয়েছে', 'copy_link': 'লিংক কপি করুন',
    'code_title': 'কোডটি লিখুন', 'sent_to': 'কোড পাঠানো হয়েছে', 'check_spam': 'না পেলে স্প্যাম ফোল্ডার দেখুন।',
    'open_app': 'খুলুন', 'code_label': '৬ সংখ্যার কোড', 'code_help': 'পুরো কোড পেস্ট করুন বা টাইপ করুন। ১০ মিনিট কার্যকর।',
    'verify': 'যাচাই করুন', 'checking': 'যাচাই হচ্ছে…', 'new_code': 'নতুন কোড', 'change_email': 'ইমেইল বদলান',
    'code_sent': 'নতুন কোড পাঠানো হয়েছে।',
    'join_title': 'আপনার {game} তথ্য', 'join_lead': 'যাতে প্রতিপক্ষ ও আয়োজক আপনাকে গেমে খুঁজে পান।',
    'joining_pair': 'আপনি যোগ দিচ্ছেন', 'joining_pair_tail': 'এর ডুও হিসেবে। জুটি নিশ্চিত করতে গেম আইডি দিন।',
    'self_note': 'Game Passport লাগবে না। তথ্যটি শুধু এই টুর্নামেন্টের জন্য, যাচাইকৃত নয়।',
    'from_passport': 'আপনার Game Passport থেকে', 'in_game_name': 'গেমের ভেতরের নাম', 'choose': 'বেছে নিন',
    'add_messenger': 'Messenger নাম যোগ করুন', 'messenger': 'Messenger নাম', 'optional': 'ঐচ্ছিক',
    'organizers_only': 'শুধু আয়োজকরা দেখবেন।',
    'full_note': 'সব জায়গা পূর্ণ। আপনি অপেক্ষমাণ তালিকায় যোগ হবেন, জায়গা খালি হলে উঠে আসবেন। কোনো টাকা কাটা হবে না।',
    'duo_legend': 'এটি ২ জনের টুর্নামেন্ট', 'have_partner': 'আমার পার্টনার আছে',
    'have_partner_help': 'একটি লিংক পাবেন। পার্টনার খুললেই জুটি যুক্ত হবে।', 'need_partner': 'আমার পার্টনার দরকার',
    'need_partner_help': 'আয়োজক আপনাকে অন্য খেলোয়াড়ের সাথে জুড়ে দেবেন।',
    'agree_pre': 'আমি', 'rules': 'টুর্নামেন্টের নিয়ম', 'agree_post': 'মেনে নিচ্ছি',
    'continue': 'এগিয়ে যান', 'join_wait': 'অপেক্ষমাণ তালিকায় যোগ দিন', 'join': 'টুর্নামেন্টে যোগ দিন',
    'joining': 'যোগ করা হচ্ছে…', 'not_you': 'আপনি নন?', 'signed_in_as': 'সাইন ইন আছেন',
    'invite_title': 'পার্টনারকে পাঠান',
    'invite_lead': 'পার্টনার লিংক খুলে গেম আইডি দিলেই দুজনে যুক্ত। লিংকটি {days} দিন কার্যকর।',
    'invite_link': 'আমন্ত্রণ লিংক', 'copy_invite': 'আমন্ত্রণ লিংক কপি করুন', 'whatsapp': 'WhatsApp-এ পাঠান',
    'invite_help': 'Messenger-এর জন্য লিংক কপি করে চ্যাটে পেস্ট করুন। লিংক আবার পেতে যে কোনো সময় এই পাতায় আসুন।',
    'player': 'খেলোয়াড়', 'starts': 'শুরু', 'soon': 'শিগগিরই', 'status': 'অবস্থা', 'open_hub': 'আমার হাব খুলুন',
    'st_confirmed': 'নিশ্চিত', 'st_waitlisted': 'অপেক্ষমাণ', 'st_pending': 'অনুমোদনের অপেক্ষায়',
    'done_confirmed': 'আপনি যুক্ত হয়েছেন', 'done_confirmed_body': 'আপনার জায়গা নিশ্চিত।',
    'done_waitlisted': 'অপেক্ষমাণ তালিকা #{n}',
    'done_waitlisted_body': 'সব জায়গা পূর্ণ। কেউ সরে গেলে আপনি নিজে থেকেই উঠে আসবেন।',
    'done_pending': 'নিবন্ধন জমা হয়েছে', 'done_pending_body': 'আয়োজক আপনার জায়গা নিশ্চিত করবেন।',
    'done_other': 'আপনার নিবন্ধন', 'done_other_body': 'অবস্থা: {status}',
    'next': 'এরপর কী হবে', 'next_approve': 'আয়োজক আপনার এন্ট্রি অনুমোদন করবেন',
    'next_checkin': 'শুরুর আগে হাব থেকে চেক-ইন করুন', 'next_match': 'গ্রুপ ও ম্যাচের সময় হাবে দেখা যাবে',
    'full_title': 'টুর্নামেন্ট ও অপেক্ষমাণ তালিকা পূর্ণ',
    'full_body': 'কোনো জায়গা খালি নেই। জায়গা খুললে টুর্নামেন্টের পাতায় দেখা যাবে।',
    'closed_title': 'নিবন্ধন বন্ধ', 'closed_body': 'এই টুর্নামেন্টে এখন নতুন খেলোয়াড় নেওয়া হচ্ছে না।',
    'tournament_page': 'টুর্নামেন্টের পাতা', 'dead_title': 'লিংকটি কাজ করছে না',
    'dead_body': 'লিংকটি বন্ধ করা হয়েছে বা মেয়াদ শেষ। আয়োজকের কাছে নতুন লিংক চান।', 'browse': 'টুর্নামেন্ট দেখুন',
    'details': 'বিস্তারিত ও নিয়ম', 'password': 'পাসওয়ার্ড দিয়ে সাইন ইন',
    'offline': 'ইন্টারনেট সংযোগ নেই। সংযোগ দেখে আবার চেষ্টা করুন।',
    'add_details': 'আরও তথ্য যোগ করুন', 'find_it': 'কোথায় পাবেন',
    'menu_note': 'গেমের ভার্সন ও ভাষাভেদে মেনুর নাম আলাদা হতে পারে।',
    'email_typo': 'ইমেইলটি ভুল লেখা মনে হচ্ছে, তাই কোড পৌঁছাবে না। আপনি কি {hint} বোঝাতে চেয়েছেন? ঠিক করে আবার দিন।',
    'email_invalid': 'সঠিক ইমেইল ঠিকানা দিন।', 'email_failed': 'কোড পাঠানো যায়নি। এক মিনিট পরে আবার চেষ্টা করুন।',
    'account_blocked': 'এই ইমেইলের অ্যাকাউন্টে এখন সাইন ইন করা যাচ্ছে না। সাপোর্টে যোগাযোগ করুন।',
    'throttled': 'অনেকবার চেষ্টা হয়েছে। {minutes} মিনিট পরে আবার চেষ্টা করুন।',
    'too_soon': 'কোড একটু আগেই পাঠানো হয়েছে। কিছুক্ষণ পরে আবার চান।',
    'code_invalid': 'কোডটি সঠিক নয়। দেখে আবার দিন।', 'code_expired': 'কোডের মেয়াদ শেষ। নতুন কোড নিন।',
    'code_locked': 'অনেকবার ভুল হয়েছে। নতুন কোড নিন।',
    'identity_in_use': 'এই গেম আইডি অন্য অ্যাকাউন্টে যুক্ত। আয়োজকের সাহায্য নিন।',
    'passport_cooldown': 'আপনি সম্প্রতি এই গেমের আইডি সরিয়েছেন, তাই এখনই আবার যোগ করা যাবে না। আয়োজকের সাহায্য নিন।',
    'field_required': 'এটি দিতে হবে', 'bad_choice': 'তালিকা থেকে একটি বেছে নিন।',
    'consent': 'নিয়ম মানতে বক্সে টিক দিন।',
    'invite_invalid': 'এই পার্টনার লিংকটি আর কার্যকর নয়। পার্টনারের কাছে নতুন লিংক চান।',
    'invite_used': 'আপনার পার্টনার আগেই অন্য কারও সাথে যুক্ত হয়েছেন।',
    'self_invite': 'এটি আপনার নিজের লিংক। পার্টনারকে পাঠান।', 'already_in': 'আপনি আগেই এই টুর্নামেন্টে যুক্ত আছেন।',
    'waitlist_confirm': 'এইমাত্র সব জায়গা পূর্ণ হয়ে গেছে, তাই আপনাকে যুক্ত করা হয়নি। অপেক্ষমাণ তালিকায় থাকতে চাইলে '
                        '"অপেক্ষমাণ তালিকায় যোগ দিন" চাপুন।',
    'partner_waitlist': 'পার্টনার লিংক বানানোর পরে সব জায়গা পূর্ণ হয়েছে, তাই আপনাদের কাউকেই যুক্ত করা হয়নি। '
                        'অপেক্ষমাণ তালিকা চাইলে পার্টনারকে নতুন লিংক পাঠাতে বলুন।',
    'generic': 'নিবন্ধন করা যায়নি। আবার চেষ্টা করুন।',
}

COPY = {'en': _EN, 'bn': _BN}

# Where each eFootball detail is found in the game. Menu words stay as the game shows them.
EFOOTBALL_HELP = {
    'user_id': {
        'en': 'Open eFootball → Extras → User Information → User Personal Information (or User Details). Your User ID '
              'is listed there.',
        'bn': 'eFootball গেমটি খুলুন। Extras থেকে User Information-এ যান। User Personal Information বা User Details '
              'মেনুতে আপনার User ID পাবেন।',
    },
    'username': {
        'en': 'Extras → User Information → User Details → Username. Type it exactly as the game shows it.',
        'bn': 'User Details থেকে আপনার Username দেখুন। গেমে নামটি যেভাবে আছে, ঠিক সেভাবেই লিখুন।',
    },
    'team_name': {
        'en': 'Game Plan → tap your team icon → Base Team Settings → Team Name.',
        'bn': 'Game Plan থেকে আপনার দলের আইকনে চাপ দিন। Base Team Settings-এ আপনার Team Name দেখতে পাবেন।',
    },
    'konami_id': {
        'en': 'Your KONAMI account ID, not your User ID. Never share your KONAMI password or login codes.',
        'bn': 'এটি আপনার KONAMI অ্যাকাউন্টের আইডি, User ID নয়। KONAMI পাসওয়ার্ড বা লগইন কোড কাউকে দেবেন না।',
    },
}


def field_help(game, name: str, lang: str) -> str:
    if not str(getattr(game, 'slug', '')).startswith('efootball'):
        return ''
    return EFOOTBALL_HELP.get(name, {}).get(lang, '')


def language(request) -> str:
    """The visitor's explicit choice, else the site's Quick Join default (Bangla)."""
    for choice in (request.GET.get('lang'), request.COOKIES.get('qj_lang')):
        if choice in LANGS:
            return choice
    return getattr(settings, 'QUICK_JOIN_LANG', 'bn')
