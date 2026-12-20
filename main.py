# -*- coding: utf-8 -*-
#SwezaOtpServices
import asyncio, html, inspect, json, logging, os, random, re, subprocess, sys, threading, time, zlib
from collections import deque
from datetime import datetime, timedelta, timezone

# ── BOT ────────────────────────────────────────────────────────────
TOKEN = "9168047551:AAEkdh1tgCjGBEchA_DYhOs6Ix6EtVzn7n8"   # @BotFather'dan alınan bot tokeni
BOT_ADI = "Stalin OTP"                # menülerde ve mesajlarda görünen bot adı
BOT_KULLANICI_ADI = "portosaha_bot"     # botun kullanıcı adı (başında @ olmadan) — davet linkinde kullanılır

# ── YETKİLİLER ─────────────────────────────────────────────────────
ADMIN_ID = "9195108334"                   # ana admin (owner) Telegram ID'si
EK_ADMINLER = []                          # ek adminler, örn: [123456789, 987654321]
KURUCU = "pythonuzmani"                       # "Yapımcı / Destek / Owner" butonlarında görünen kullanıcı adı

# ── KANAL / GRUP / LİNKLER ─────────────────────────────────────────
OTP_LINK = "https://t.me/cezievi"   # "OTP Grubu" butonunun linki
OTP_GRUP_ID = "0"                # gelen kodların yayınlandığı grup/kanal ID'si (0 yaparsan yayın kapanır)

# Zorunlu kanallar (id, link, ad) burada değil: bot içinde Admin Paneli → Zorunlu Kanallar'dan eklenir/düzenlenir.
REF_SAYI = 0                              # botu açmak için davet edilmesi gereken kişi sayısı (adminler hariç)

# ── API (Sweza Otp Services) ───────────────────────────────────────
API_ADI = "Sweza Otp Services"
API_URL = "https://sweza.onrender.com/api/bot"   # Sweza Otp Services adresi
API_POLL_SANIYE = 1                       # API kaç saniyede bir sorgulansın (API önbelleği 1 sn, daha sık sormanın anlamı yok)

# ── STOK ───────────────────────────────────────────────────────────
STOK_OMUR = 259200                        # stoktaki numara kaç saniye yaşasın (259200 = 3 gün)
STOK_DOLUM_SURE = 60                      # genel stok kaç saniyede bir yüklensin
STOK_DOLUM_SAYI = 50                      # her yüklemede kaç numara
STOK_TG_SURE = 120                        # Telegram stoğu kaç saniyede bir yüklensin
STOK_TG_MIN = 40                          # Telegram: her seferinde en az kaç numara
STOK_TG_MAX = 70                          # Telegram: her seferinde en fazla kaç numara

# ── NUMARA / SÜRELER ───────────────────────────────────────────────
NUMARA_SURE = 600                         # verilen numara kaç saniye kullanıcıda kalsın (600 = 10 dk)
KULLANILAN_SURE = 259200                  # kullanılan numara kaç saniye tekrar verilmesin (3 gün)
IZLE_SURE = 900                           # kod geldikten sonra numara kaç saniye izlensin (900 = 15 dk)
TOPLU_SAYI = 5                            # toplu numara alımında kaç numara verilsin
TOPLU_MASKE = False                       # True: toplu numaralar maskeli gösterilir
ADMIN_BILDIRIM = True                     # adminlere bot başlangıç/hata bildirimi gitsin mi

# ── VERİ KLASÖRÜ ───────────────────────────────────────────────────
DATA_DIR = os.path.join(os.environ.get("DATA_DIR") or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or ".", "novaotp_data")

# ─── Aşağısı otomatik: ayarlardan türetilen değerler (dokunma) ─────
TOKEN = os.environ.get("BOT_TOKEN") or TOKEN
OWNER_ID = int(re.sub(r"\D", "", str(ADMIN_ID)) or 0)
ADMINS = [OWNER_ID] + [int(re.sub(r"\D", "", str(x))) for x in EK_ADMINLER if re.sub(r"\D", "", str(x))]
_gid = str(os.environ.get("OTP_GRUP_ID") or OTP_GRUP_ID)
OTP_GRUP_ID = int(_gid) if _gid.lstrip("-").isdigit() else _gid
APIS = [{"name": API_ADI, "url": os.environ.get("API_URL") or API_URL}]
# ═══════════════════════════════════════════════════════════════════


def _paket_kur():
    for imp, pip in (("requests", "requests"), ("telegram", "python-telegram-bot>=22.7")):
        try:
            __import__(imp)
        except ImportError:
            print(f"📦 {pip} kuruluyor...", flush=True)
            subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", pip])


_paket_kur()

import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, CopyTextButton
from telegram.error import BadRequest, Forbidden, RetryAfter
from telegram.ext import (ApplicationBuilder, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, filters)

STATE_FILE = os.path.join(DATA_DIR, "state.json")
os.makedirs(DATA_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.WARNING, format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.FileHandler(os.path.join(DATA_DIR, "bot.log"), encoding="utf-8"), logging.StreamHandler()])
log = logging.getLogger("novaotp")
log.setLevel(logging.INFO)
for _n in ("httpx", "httpcore", "urllib3", "requests", "telegram"):
    logging.getLogger(_n).setLevel(logging.WARNING)

TR_TZ = timezone(timedelta(hours=3))


def simdi_str(fmt="%H:%M"):
    return datetime.now(TR_TZ).strftime(fmt)


ULKE = {
    "1": ("US", "ABD / Kanada", "🇺🇸", "5224321781321442532"),
    "7": ("RU", "Rusya", "🇷🇺", "5280582975270963511"),
    "20": ("EG", "Mısır", "🇪🇬", "5222161185138292290"),
    "27": ("ZA", "Güney Afrika", "🇿🇦", "5224696216570309138"),
    "30": ("GR", "Yunanistan", "🇬🇷", "5222463490706389920"),
    "31": ("NL", "Hollanda", "🇳🇱", "5224516489368841614"),
    "32": ("BE", "Belçika", "🇧🇪", "5224513182244024630"),
    "33": ("FR", "Fransa", "🇫🇷", "5222029789203804982"),
    "34": ("ES", "İspanya", "🇪🇸", "5222024776976970940"),
    "36": ("HU", "Macaristan", "🇭🇺", "5224691998912427164"),
    "39": ("IT", "İtalya", "🇮🇹", "5222460101977190141"),
    "40": ("RO", "Romanya", "🇷🇴", "5222273794885826118"),
    "41": ("CH", "İsviçre", "🇨🇭", "5224707263226194753"),
    "43": ("AT", "Avusturya", "🇦🇹", "5224520754271366661"),
    "44": ("GB", "İngiltere", "🇬🇧", "5224518800061245598"),
    "45": ("DK", "Danimarka", "🇩🇰", "5222297215342490217"),
    "46": ("SE", "İsveç", "🇸🇪", "5222201098269373561"),
    "47": ("NO", "Norveç", "🇳🇴", "5224465228934163949"),
    "48": ("PL", "Polonya", "🇵🇱", "5224670399521892983"),
    "49": ("DE", "Almanya", "🇩🇪", "5222165617544542414"),
    "51": ("PE", "Peru", "🇵🇪", "5224482026551258766"),
    "52": ("MX", "Meksika", "🇲🇽", "5221971386238514431"),
    "53": ("CU", "Küba", "🇨🇺", ""),
    "54": ("AR", "Arjantin", "🇦🇷", "5221980461504411710"),
    "55": ("BR", "Brezilya", "🇧🇷", "5224688610183228070"),
    "56": ("CL", "Şili", "🇨🇱", "5222350726340032308"),
    "57": ("CO", "Kolombiya", "🇨🇴", "5224455152940886669"),
    "58": ("VE", "Venezuela", "🇻🇪", ""),
    "60": ("MY", "Malezya", "🇲🇾", "5224312886444174057"),
    "61": ("AU", "Avustralya", "🇦🇺", "5224659803837574114"),
    "62": ("ID", "Endonezya", "🇮🇩", "5224405893960969756"),
    "63": ("PH", "Filipinler", "🇵🇭", "5222065042295376892"),
    "64": ("NZ", "Yeni Zelanda", "🇳🇿", "5224573595254009705"),
    "65": ("SG", "Singapur", "🇸🇬", "5224194023224257181"),
    "66": ("TH", "Tayland", "🇹🇭", "5224638530864556281"),
    "76": ("KZ", "Kazakistan", "🇰🇿", "5222276376161171525"),
    "77": ("KZ", "Kazakistan", "🇰🇿", "5222276376161171525"),
    "81": ("JP", "Japonya", "🇯🇵", "5222390089715299207"),
    "82": ("KR", "Güney Kore", "🇰🇷", "5222345550904439270"),
    "84": ("VN", "Vietnam", "🇻🇳", "5222359651282071925"),
    "86": ("CN", "Çin", "🇨🇳", "5224435456220868088"),
    "90": ("TR", "Türkiye", "🇹🇷", "5224601903383457698"),
    "91": ("IN", "Hindistan", "🇮🇳", "5222300011366200403"),
    "92": ("PK", "Pakistan", "🇵🇰", "5224637061985742245"),
    "93": ("AF", "Afganistan", "🇦🇫", "5222096009009575868"),
    "94": ("LK", "Sri Lanka", "🇱🇰", "5224277294050192388"),
    "95": ("MM", "Myanmar", "🇲🇲", ""),
    "98": ("IR", "İran", "🇮🇷", "5224374154152653367"),
    "212": ("MA", "Fas", "🇲🇦", "5224530035695693965"),
    "213": ("DZ", "Cezayir", "🇩🇿", "5224260376174015500"),
    "216": ("TN", "Tunus", "🇹🇳", "5221991375016310330"),
    "218": ("LY", "Libya", "🇱🇾", "5222194286451242896"),
    "220": ("MR", "Mauritanya", "🇲🇷", ""),
    "221": ("SN", "Senegal", "🇸🇳", "5224358988623130949"),
    "223": ("ML", "Mali", "🇲🇱", "5224322352552096671"),
    "224": ("GN", "Gine", "🇬🇳", "5222337588035073000"),
    "225": ("CI", "Fildişi Sahili", "🇨🇮", ""),
    "226": ("BF", "Burkina Faso", "🇧🇫", "5222356541725749790"),
    "227": ("NE", "Nijer", "🇳🇪", "5222099049846420864"),
    "228": ("TG", "Togo", "🇹🇬", "5222408051268532030"),
    "229": ("BJ", "Benin", "🇧🇯", "5222024115552009151"),
    "230": ("MU", "Mauritius", "🇲🇺", "5224238347286752315"),
    "231": ("LR", "Liberya", "🇱🇷", "5221998371518034740"),
    "232": ("SL", "Sierra Leone", "🇸🇱", "5224420995065983217"),
    "233": ("GH", "Gana", "🇬🇭", "5224511339703056124"),
    "234": ("NG", "Nijerya", "🇳🇬", "5224723614166691638"),
    "235": ("TD", "Çad", "🇹🇩", "5222060468155204001"),
    "236": ("CF", "Orta Afrika Cumhuriyeti", "🇨🇫", "5222073662294733523"),
    "237": ("CM", "Kamerun", "🇨🇲", "5222270788408717651"),
    "238": ("CV", "Cabo Verde", "🇨🇻", "5222347737042792258"),
    "239": ("ST", "São Tomé ve Príncipe", "🇸🇹", "5221953304426198315"),
    "240": ("GQ", "Ekvator Ginesi", "🇬🇶", "5222172811614762423"),
    "241": ("GA", "Gabon", "🇬🇦", "5224669733801963467"),
    "242": ("CG", "Kongo", "🇨🇬", "5222104268231684600"),
    "243": ("CD", "Demokratik Kongo Cumhuriyeti", "🇨🇩", "5224398158724871677"),
    "244": ("AO", "Angola", "🇦🇴", "5224379767674907895"),
    "245": ("GW", "Gine-Bissau", "🇬🇼", "5224705704153066489"),
    "248": ("SC", "Seychelles", "🇸🇨", "5224467496676896871"),
    "249": ("SD", "Sudan", "🇸🇩", "5224372990216514135"),
    "250": ("RW", "Ruanda", "🇷🇼", "5222449197055227754"),
    "251": ("ET", "Etiyopya", "🇪🇹", "5224467805914542024"),
    "252": ("SO", "Somali", "🇸🇴", "5222370504664428325"),
    "253": ("DJ", "Cibuti", "🇩🇯", "5224203012590810589"),
    "254": ("KE", "Kenya", "🇰🇪", "5222089648163009103"),
    "255": ("TZ", "Tanzanya", "🇹🇿", "5224397364155923150"),
    "256": ("UG", "Uganda", "🇺🇬", "5222464040462200940"),
    "257": ("BI", "Burundi", "🇧🇮", "5224490444687158452"),
    "258": ("MZ", "Mozambik", "🇲🇿", "5222470388423864826"),
    "260": ("ZM", "Zambia", "🇿🇲", "5224646626877911277"),
    "261": ("MG", "Madagaskar", "🇲🇬", "5222042605386217334"),
    "262": ("RE", "Réunion", "🇷🇪", ""),
    "263": ("ZW", "Zimbabve", "🇿🇼", "5222060442385397848"),
    "264": ("NA", "Namibya", "🇳🇦", "5224690826386351746"),
    "265": ("MW", "Malavi", "🇲🇼", ""),
    "266": ("LS", "Lesotho", "🇱🇸", "5224245850594619415"),
    "267": ("BW", "Botsvana", "🇧🇼", "5224288456670196085"),
    "268": ("SZ", "Eswatini", "🇸🇿", "5224269666188274723"),
    "269": ("KM", "Komorlar", "🇰🇲", "5222398735484466247"),
    "290": ("SH", "Saint Helena", "🇸🇭", ""),
    "291": ("ER", "Eritre", "🇪🇷", ""),
    "297": ("AW", "Aruba", "🇦🇼", ""),
    "298": ("FO", "Faroe Adaları", "🇫🇴", "5280985770188885026"),
    "350": ("GI", "Cebelitarık", "🇬🇮", ""),
    "351": ("PT", "Portekiz", "🇵🇹", "5224404094369672274"),
    "352": ("LU", "Lüksemburg", "🇱🇺", "5224499567197700690"),
    "353": ("IE", "İrlanda", "🇮🇪", "5224257017509588818"),
    "354": ("IS", "İzlanda", "🇮🇸", "5222063229819172521"),
    "355": ("AL", "Arnavutluk", "🇦🇱", "5224312057515486246"),
    "356": ("MT", "Malta", "🇲🇹", "5224731388057497620"),
    "357": ("CY", "Kıbrıs", "🇨🇾", "5222431454545327055"),
    "358": ("FI", "Finlandiya", "🇫🇮", "5224282903277482188"),
    "359": ("BG", "Bulgaristan", "🇧🇬", "5222092074819530668"),
    "370": ("LT", "Litvanya", "🇱🇹", "5224245902134226386"),
    "371": ("LV", "Letonya", "🇱🇻", "5224401229626484931"),
    "372": ("EE", "Estonya", "🇪🇪", "5222195463272281351"),
    "373": ("MD", "Moldova", "🇲🇩", "5224216473018314447"),
    "374": ("AM", "Ermenistan", "🇦🇲", "5224369957969603463"),
    "375": ("BY", "Belarus", "🇧🇾", "5280820319458707404"),
    "376": ("AD", "Andorra", "🇦🇩", "5221987861733061751"),
    "377": ("MC", "Monako", "🇲🇨", "5221937224068640464"),
    "378": ("SM", "San Marino", "🇸🇲", ""),
    "379": ("VA", "Vatikan", "🇻🇦", "5222420266155520507"),
    "380": ("UA", "Ukrayna", "🇺🇦", "5222250679371839695"),
    "381": ("RS", "Sırbistan", "🇷🇸", "5222145396838512729"),
    "382": ("ME", "Karadağ", "🇲🇪", "5224463399278096980"),
    "383": ("XK", "Kosova", "🇽🇰", "5222197129719592160"),
    "385": ("HR", "Hırvatistan", "🇭🇷", "5221967765581085099"),
    "386": ("SI", "Slovenya", "🇸🇮", "5224660718665607511"),
    "387": ("BA", "Bosna ve Hersek", "🇧🇦", "5224496092569155254"),
    "389": ("MK", "Kuzey Makedonya", "🇲🇰", "5222470435668505656"),
    "420": ("CZ", "Çek Cumhuriyeti", "🇨🇿", "5222073533445714675"),
    "421": ("SK", "Slovakya", "🇸🇰", "5222401879400528047"),
    "500": ("FK", "Falkland Adaları", "🇫🇰", ""),
    "501": ("BZ", "Belize", "🇧🇿", "5224316292353241916"),
    "502": ("GT", "Guatemala", "🇬🇹", "5222128302868672826"),
    "503": ("SV", "El Salvador", "🇸🇻", "5224337131534559907"),
    "504": ("HN", "Honduras", "🇭🇳", "5222229234600130045"),
    "505": ("NI", "Nikaragua", "🇳🇮", ""),
    "506": ("CR", "Kosta Rika", "🇨🇷", "5222453801260168022"),
    "507": ("PA", "Panama", "🇵🇦", "5222111719999945107"),
    "508": ("PM", "Saint Pierre ve Miquelon", "🇵🇲", ""),
    "509": ("HT", "Haiti", "🇭🇹", "5224683146984831315"),
    "590": ("GP", "Guadeloupe", "🇬🇵", ""),
    "591": ("BO", "Bolivya", "🇧🇴", "5224675484763170798"),
    "592": ("GY", "Guyana", "🇬🇾", "5224570532942329532"),
    "593": ("EC", "Ekvador", "🇪🇨", "5224191188545840926"),
    "594": ("GF", "Fransız Guyanası", "🇬🇫", ""),
    "595": ("PY", "Paraguay", "🇵🇾", "5222152565138929235"),
    "596": ("MQ", "Martinik", "🇲🇶", "5281027792148909351"),
    "597": ("SR", "Surinam", "🇸🇷", "5224567367551428669"),
    "598": ("UY", "Uruguay", "🇺🇾", "5222466849370813232"),
    "599": ("BQ", "Bonaire, Sint Eustatius ve Saba", "🇧🇶", ""),
    "670": ("TL", "Doğu Timor", "🇹🇱", "5224515905253291409"),
    "671": ("GU", "Guam", "🇬🇺", ""),
    "672": ("AX", "Aland", "🇦🇽", ""),
    "673": ("BN", "Brunei", "🇧🇳", "5224435958732042406"),
    "674": ("NR", "Nauru", "🇳🇷", ""),
    "675": ("PG", "Papua Yeni Gine", "🇵🇬", "5224500164198149905"),
    "676": ("TO", "Tonga", "🇹🇴", ""),
    "677": ("SB", "Solomon Adaları", "🇸🇧", "5222290588207954120"),
    "678": ("VU", "Vanuatu", "🇻🇺", "5222126748090512778"),
    "679": ("FJ", "Fiji", "🇫🇯", "5221962676044838178"),
    "681": ("WF", "Wallis ve Futuna", "🇼🇫", ""),
    "682": ("CK", "Cook Adaları", "🇨🇰", ""),
    "683": ("NU", "Niue", "🇳🇺", ""),
    "684": ("AS", "Amerikan Samoası", "🇦🇸", ""),
    "685": ("WS", "Samoa", "🇼🇸", "5224660353593387686"),
    "686": ("KI", "Kiribati", "🇰🇮", "5224652244695134610"),
    "687": ("NC", "Yeni Kaledonya", "🇳🇨", ""),
    "688": ("XX", "Nauru", "🇳🇷", ""),
    "689": ("PF", "Polinezyası", "🇵🇫", ""),
    "690": ("TK", "Tokelau", "🇹🇰", ""),
    "691": ("FM", "Mikronezya", "🇫🇲", "5222280486444873367"),
    "692": ("MH", "Marshall Adaları", "🇲🇭", "5224538449536624503"),
    "850": ("KP", "Kuzey Kore", "🇰🇵", ""),
    "852": ("HK", "Hong Kong", "🇭🇰", ""),
    "853": ("MO", "Makao", "🇲🇴", ""),
    "855": ("KH", "Kamboçya", "🇰🇭", "5224189882875785448"),
    "856": ("LA", "Laos", "🇱🇦", "5224200843632324642"),
    "880": ("BD", "Bangladeş", "🇧🇩", "5224407289825340729"),
    "886": ("TW", "Tayvan", "🇹🇼", ""),
    "960": ("MV", "Maldivler", "🇲🇻", "5224393700548814960"),
    "961": ("LB", "Lübnan", "🇱🇧", "5222244425899455269"),
    "962": ("JO", "Ürdün", "🇯🇴", "5222292177345853436"),
    "963": ("SY", "Suriye", "🇸🇾", ""),
    "964": ("IQ", "Irak", "🇮🇶", "5221980268230882832"),
    "965": ("KW", "Kuveyt", "🇰🇼", "5221949726718442491"),
    "966": ("SA", "Suudi Arabistan", "🇸🇦", "5224698145010624573"),
    "967": ("YE", "Yemen", "🇾🇪", "5222300655611294950"),
    "968": ("OM", "Umman", "🇴🇲", "5222396686785066306"),
    "970": ("PS", "Filistin", "🇵🇸", "5222041677673282461"),
    "971": ("AE", "Birleşik Arap Emirlikleri", "🇦🇪", "5224565851427976312"),
    "972": ("IL", "İsrail", "🇮🇱", "5224720599099648709"),
    "973": ("BH", "Bahreyn", "🇧🇭", "5224492892818518587"),
    "974": ("QA", "Katar", "🇶🇦", "5222225596762830469"),
    "975": ("BT", "Bhutan", "🇧🇹", "5224541065171710147"),
    "976": ("MN", "Moğolistan", "🇲🇳", "5224192257992701543"),
    "977": ("NP", "Nepal", "🇳🇵", "5222444378101925267"),
    "992": ("TJ", "Tacikistan", "🇹🇯", "5222217865821696536"),
    "993": ("TM", "Türkmenistan", "🇹🇲", "5224256935905208951"),
    "994": ("AZ", "Azerbaycan", "🇦🇿", "5224426544163728284"),
    "995": ("GE", "Gürcistan", "🇬🇪", "5222152195771742239"),
    "996": ("KG", "Kırgızistan", "🇰🇬", "5224388147156102493"),
    "998": ("UZ", "Özbekistan", "🇺🇿", "5222404546575219535"),
    "1242": ("BS", "Bahamalar", "🇧🇸", "5224504167107668172"),
    "1246": ("BB", "Barbados", "🇧🇧", "5222156533688712094"),
    "1264": ("AI", "Anguilla", "🇦🇮", ""),
    "1268": ("AG", "Antigua ve Barbuda", "🇦🇬", "5224544866217765554"),
    "1284": ("VG", "Britanya Virjin Adaları", "🇻🇬", ""),
    "1340": ("VI", "ABD Virjin Adaları", "🇻🇮", "5224395882392201810"),
    "1345": ("KY", "Cayman Adaları", "🇰🇾", ""),
    "1441": ("BM", "Bermuda", "🇧🇲", "5222482143749353810"),
    "1473": ("GD", "Grenada", "🇬🇩", "5222234560359577687"),
    "1649": ("TC", "Turks ve Caicos", "🇹🇨", ""),
    "1664": ("MS", "Montserrat", "🇲🇸", ""),
    "1671": ("GU", "Guam", "🇬🇺", ""),
    "1758": ("LC", "Saint Lucia", "🇱🇨", "5222000927023577045"),
    "1767": ("DM", "Dominika", "🇩🇲", "5222337489250824921"),
    "1784": ("VC", "Saint Vincent", "🇻🇨", "5224541228380467535"),
    "1787": ("PR", "Porto Riko", "🇵🇷", "5224220115150582423"),
    "1809": ("DO", "Dominik Cumhuriyeti", "🇩🇴", "5224286412265763450"),
    "1829": ("DO", "Dominik Cumhuriyeti", "🇩🇴", "5224286412265763450"),
    "1849": ("DO", "Dominik Cumhuriyeti", "🇩🇴", "5224286412265763450"),
    "1868": ("TT", "Trinidad ve Tobago", "🇹🇹", "5224391883777651050"),
    "1869": ("KN", "Saint Kitts ve Nevis", "🇰🇳", ""),
    "1876": ("JM", "Jamaika", "🇯🇲", "5222007034467074185"),
    "1939": ("PR", "Porto Riko", "🇵🇷", "5224220115150582423"),
}


def digits(x):
    return re.sub(r"\D", "", str(x or ""))


def ulke_bul(num):
    d = digits(num)
    for n in (4, 3, 2, 1):
        if d[:n] in ULKE:
            iso, ad, bay, eid = ULKE[d[:n]]
            return d[:n], iso, ad, bay, eid
    return (d[:3] or "0"), "XX", "Bilinmeyen", "🌍", ""


def bayrak_tag(dial):
    if dial in ULKE:
        return ULKE[dial][2]
    return "🌍"


def maskele(num):
    d = digits(num)
    if not d:
        return str(num)
    dial = ulke_bul(d)[0]
    rest = d[len(dial):]
    if len(rest) > 5:
        return "+" + dial + "•" * (len(rest) - 3) + rest[-3:]
    return "+" + dial + "•" * len(rest)


PLATFORMLAR = {
    "whatsapp": ("WhatsApp", "📱", "5334998226636390258"),
    "telegram": ("Telegram", "✈️", "5330237710655306682"),
    "instagram": ("Instagram", "📸", "5319160079465857105"),
    "facebook": ("Facebook", "📘", "5323261730283863478"),
    "tiktok": ("TikTok", "🎵", "5327982530702359565"),
    "google": ("Google", "🔍", "5462878403973619446"),
    "imo": ("İmo", "💬", "5920204030570667999"),
    "discord": ("Discord", "🎮", "5325612636467903082"),
    "snapchat": ("Snapchat", "👻", "5330248916224983855"),
    "paypal": ("PayPal", "💳", "5364111181415996352"),
    "chat_gbt": ("ChatGPT", "🤖", "5359726582447487916"),
    "python": ("Python", "🐍", "5352759161945867747"),
    "rednote": ("RedNote", "📕", "5334707727933390944"),
    "bigo_live": ("Bigo Live", "📱", "5334954057192719331"),
    "twitter": ("Twitter / X", "🐦", ""),
    "pubg": ("PUBG Mobile", "🎮", ""),
    "netflix": ("Netflix", "🎬", ""),
    "tinder": ("Tinder", "🔥", ""),
    "spotify": ("Spotify", "🎧", ""),
    "steam": ("Steam", "🎮", ""),
    "trendyol": ("Trendyol", "🛍️", ""),
    "viber": ("Viber", "📞", ""),
    "line": ("Line", "🟢", ""),
    "wechat": ("WeChat", "💬", ""),
    "binance": ("Binance", "🪙", ""),
    "uber": ("Uber", "🚗", ""),
    "apple": ("Apple", "🍎", ""),
    "microsoft": ("Microsoft", "🪟", ""),
}
PLATFORM_ALIAS = {
    "wa": "whatsapp", "whatsapp business": "whatsapp", "whatsapp_business": "whatsapp", "wapp": "whatsapp",
    "tg": "telegram", "fb": "facebook", "meta": "facebook", "ig": "instagram", "gmail": "google",
    "x": "twitter", "bigo": "bigo_live", "bigo live": "bigo_live", "chatgpt": "chat_gbt", "chat gpt": "chat_gbt",
    "chat gbt": "chat_gbt", "chat_gpt": "chat_gbt", "openai": "chat_gbt", "pubg mobile": "pubg",
    "tencent": "pubg", "we chat": "wechat", "xiaohongshu": "rednote", "icloud": "apple",
}
PLATFORM_KELIME = [
    (r"whatsapp|\bwa\b", "whatsapp"), (r"telegram|t\.me", "telegram"), (r"instagram", "instagram"),
    (r"facebook|\bfb\b", "facebook"), (r"tiktok", "tiktok"), (r"google|gmail|\bg-\d{4,}", "google"),
    (r"discord", "discord"), (r"snapchat", "snapchat"), (r"twitter|x\.com", "twitter"),
    (r"\bimo\b", "imo"), (r"viber", "viber"), (r"wechat", "wechat"), (r"\bline\b", "line"),
    (r"netflix", "netflix"), (r"tinder", "tinder"), (r"spotify", "spotify"), (r"steam", "steam"),
    (r"paypal", "paypal"), (r"trendyol", "trendyol"), (r"pubg|tencent", "pubg"),
    (r"chatgpt|openai", "chat_gbt"), (r"bigo", "bigo_live"), (r"rednote|xiaohongshu", "rednote"),
    (r"binance", "binance"), (r"\buber\b", "uber"), (r"apple|icloud", "apple"), (r"microsoft", "microsoft"),
]


def platform_bul(ham, metin="", varsayilan="whatsapp"):
    h = str(ham or "").strip().lower()
    if h in PLATFORM_ALIAS:
        return PLATFORM_ALIAS[h]
    h2 = re.sub(r"[\s\-]+", "_", h)
    if h2 in PLATFORMLAR:
        return h2
    if h2 in PLATFORM_ALIAS:
        return PLATFORM_ALIAS[h2]
    low = (str(metin or "") + " " + h).lower()
    for kalip, slug in PLATFORM_KELIME:
        if re.search(kalip, low):
            return slug
    slug = re.sub(r"[^a-z0-9_]+", "", h2)[:20]
    if re.fullmatch(r"[a-z][a-z0-9_]{2,19}", slug) and slug not in ("unknown", "other", "none", "null", "sms", "bilinmeyen"):
        return slug
    return varsayilan


def plat_ad(slug):
    return PLATFORMLAR.get(slug, (slug.replace("_", " ").title(), "📱", ""))[0]


def plat_emoji(slug):
    return PLATFORMLAR.get(slug, ("", "📱", ""))[1]


def plat_tag(slug):
    p = PLATFORMLAR.get(slug)
    return p[1] if p else "📱"


URL_KALIP = re.compile(r"[^\n.!]*?(?:https?://|www\.|\bt\.me/|\bv\.whatsapp\.com/|\bwa\.me/)\S*", re.I)


def sms_temizle(metin):
    t = URL_KALIP.sub("", str(metin or ""))
    satirlar = [x.strip() for x in t.splitlines()]
    satirlar = [x for x in satirlar if x and not re.fullmatch(r"[A-Za-z0-9+/=]{11}", x)]
    return " ".join(satirlar).strip()


def kod_ayikla(metin, hazir=None):
    if hazir:
        h = str(hazir).strip()
        if re.search(r"\d{3,}", h):
            return h
    if not metin:
        return None
    m = re.search(r"(?<!\d)(\d{3})[-\s](\d{3})(?!\d)", metin)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m = re.search(r"(?<!\d)(?!(?:19|20)\d\d\b)(\d{4})[-\s](\d{4})(?!\d)", metin)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m = re.search(r"(?<!\d)(\d{2})[-\s](\d{2})[-\s](\d{2})(?!\d)", metin)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    anahtar = (r"(?:code|kod|kodu|otp|pin|password|passcode|verification|verify|doğrulama|dogrulama|"
               r"şifre|sifre|auth|codigo|código|رمز|код)")
    m = re.search(anahtar + r"\D{0,25}?(?<!\d)(\d{4,8})(?!\d)", metin, re.I)
    if m:
        return m.group(1)
    m = re.search(r"(?<!\d)(\d{4,8})(?!\d)\D{0,25}?" + anahtar, metin, re.I)
    if m:
        return m.group(1)
    aday = re.findall(r"(?<!\d)(\d{4,8})(?!\d)", metin)
    temiz = [a for a in aday if not (len(a) == 4 and a[:2] in ("19", "20"))]
    aday = temiz or aday
    if aday:
        return aday[0]
    m = re.search(anahtar + r"\D{0,25}?(?<![A-Za-z0-9])(\d{3}|\d{9,10})(?![A-Za-z0-9])", metin, re.I)
    if m:
        return m.group(1)
    m = re.search(anahtar + r"[^A-Za-z0-9]{0,25}?(?:\w{1,12}[^A-Za-z0-9]{1,3}){0,3}?(?<![A-Za-z0-9])((?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{4,10})(?![A-Za-z0-9])", metin, re.I)
    if m:
        return m.group(1)
    return None


def kopya_metni(kod):
    kod = str(kod)
    return kod if re.search(r"[A-Za-z]", kod) else (re.sub(r"\D", "", kod) or kod)


STOK = {}
BEKLEME = {}  # API'den gelen, henüz stoğa verilmemiş numaralar: plat|dial -> {num: ts}
KULLANILAN = {}
GORULEN = {}
ATAMA = {}
AKTIF = {}
KULLANICI = {}
BANLI = set()
STAT = {"toplam_kod": 0, "toplam_numara": 0}
KOD_ZAMAN = {}
ROWCACHE = {}
GONDERILEN = set()
TRAFIK = deque(maxlen=600)
APIDURUM = {}
DURUM = {"duraklat": False, "kirli": False}
BASLANGIC = time.time()
GRUP_Q = None
TOPLU = {}
TOPLU_AKTIF = {}
KANALLAR = []
KANAL_OK = {}


def kirli():
    DURUM["kirli"] = True


def bakim_metin():
    return STAT.get("bakim_mesaj") or "🛠 Bot kısa süre bakımda biraz sonra tekrar dene"


def durum_yukle(dosya=None):
    try:
        with open(dosya or STATE_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return
    STOK.update(d.get("stok", {}))
    BEKLEME.update(d.get("bekleme", {}))
    KULLANILAN.update(d.get("kullanilan", {}))
    ATAMA.update(d.get("atama", {}))
    KULLANICI.update(d.get("kullanici", {}))
    BANLI.update(d.get("banli", []))
    STAT.update(d.get("stat", {}))
    DURUM["duraklat"] = bool(STAT.get("bakim"))
    KANALLAR[:] = [x for x in (kanal_kayit(k) for k in d.get("kanallar", [])) if x]
    for x in d.get("adminler", []):
        if int(x) not in ADMINS:
            ADMINS.append(int(x))
    for n in [n for n, a in ATAMA.items() if a.get("api")]:
        del ATAMA[n]
    for n, a in ATAMA.items():
        if a.get("aktif"):
            AKTIF[a["uid"]] = n


def durum_kaydet():
    veri = {"stok": STOK, "bekleme": BEKLEME, "kullanilan": KULLANILAN, "atama": ATAMA, "kullanici": KULLANICI,
            "banli": sorted(BANLI), "stat": STAT, "kanallar": KANALLAR,
            "adminler": [a for a in ADMINS if a != OWNER_ID]}
    gecici = STATE_FILE + ".tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False)
    os.replace(gecici, STATE_FILE)
    DURUM["kirli"] = False


def stok_ekle(plat, num, ts=None, manuel=False):
    if len(num) < 7:
        return
    dial = ulke_bul(num)[0]
    STOK.setdefault(f"{plat}|{dial}", {})[num] = ts or time.time()
    if manuel:
        liste = STAT.setdefault("manuel", [])
        if num not in liste:
            liste.append(num)
            del liste[:-5000]
    kirli()


TG_PLAT = "telegram"


def _plat_uyar(anahtar, plat, haric):
    if plat is None:
        return True
    p = anahtar.split("|")[0]
    return (p != plat) if haric else (p == plat)


def stok_dagit(sayi=None, plat=None, haric=False):
    """Bekleme havuzundan en taze numaraları stoğa aktarır (platformlar arası adil dağıtım).
    plat: sadece bu platform; haric=True ise bu platform hariç."""
    sayi = STOK_DOLUM_SAYI if sayi is None else sayi
    simdi = time.time()
    yasak = yasakli_numaralar()
    gruplar = {}
    for anahtar, nums in BEKLEME.items():
        if not _plat_uyar(anahtar, plat, haric):
            continue
        for n, ts in nums.items():
            if n not in yasak and n not in KULLANILAN and simdi - ts < STOK_OMUR:
                gruplar.setdefault(anahtar, []).append((ts, anahtar, n))
    for g in gruplar.values():
        g.sort(reverse=True)
    sira = sorted(gruplar.values(), key=lambda g: -g[0][0])
    secilen = []
    while len(secilen) < sayi and any(sira):
        for g in sira:
            if g and len(secilen) < sayi:
                secilen.append(g.pop(0))
    if secilen:
        # yeni stok eklenmeden önce eski stoğu sil (çöp numara kalmasın), elle eklenenler hariç
        manuel = set(STAT.get("manuel", []))
        for anahtar in [k for k in STOK if _plat_uyar(k, plat, haric)]:
            kalan = {n: ts for n, ts in STOK[anahtar].items() if n in manuel}
            if kalan:
                STOK[anahtar] = kalan
            else:
                del STOK[anahtar]
    for _, anahtar, n in secilen:
        STOK.setdefault(anahtar, {})[n] = simdi
        grup = BEKLEME.get(anahtar)
        if grup is not None:
            grup.pop(n, None)
            if not grup:
                BEKLEME.pop(anahtar, None)
    for anahtar in list(BEKLEME):
        BEKLEME[anahtar] = {n: ts for n, ts in BEKLEME[anahtar].items() if simdi - ts < STOK_OMUR}
        if not BEKLEME[anahtar]:
            del BEKLEME[anahtar]
    kirli()
    return len(secilen)


async def stok_dolum_dongu(app):
    STAT.setdefault("son_dolum", time.time())
    STAT.setdefault("son_tg_dolum", time.time())
    while True:
        await asyncio.sleep(5)
        simdi = time.time()
        try:
            if simdi - STAT.get("son_tg_dolum", 0) >= STOK_TG_SURE:
                adet = random.randint(STOK_TG_MIN, STOK_TG_MAX)
                n = stok_dagit(sayi=adet, plat=TG_PLAT)
                STAT["son_tg_dolum"] = simdi
                kirli()
                log.info(f"📦 Telegram stok: {n} numara (hedef {adet})")
            if simdi - STAT.get("son_dolum", 0) >= STOK_DOLUM_SURE:
                n = stok_dagit(sayi=STOK_DOLUM_SAYI, plat=TG_PLAT, haric=True)
                STAT["son_dolum"] = simdi
                kirli()
                log.info(f"📦 Stok dağıtıldı: {n} numara")
        except Exception as e:
            log.error(f"Stok dağıtım hatası: {e}")


def _mmss(saniye):
    m, s = divmod(max(0, int(saniye)), 60)
    return f"{m} dk {s} sn"


def dagitim_metni():
    simdi = time.time()
    kalan_genel = STOK_DOLUM_SURE - (simdi - STAT.get("son_dolum", simdi))
    kalan_tg = STOK_TG_SURE - (simdi - STAT.get("son_tg_dolum", simdi))
    bekleme = sum(len(v) for v in BEKLEME.values())
    tg_bek = sum(len(v) for k, v in BEKLEME.items() if k.split("|")[0] == TG_PLAT)
    return (f"<b>⏱ Stok Dağıtım</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"📱 Telegram: her <code>{STOK_TG_SURE // 60}</code> dakikada <code>{STOK_TG_MIN}-{STOK_TG_MAX}</code> numara\n"
            f"   Sonraki: <code>{_mmss(kalan_tg)}</code> · havuz: <code>{tg_bek}</code>\n"
            f"🌐 Diğer: her <code>{STOK_DOLUM_SURE // 60}</code> dakikada <code>{STOK_DOLUM_SAYI}</code> numara\n"
            f"   Sonraki: <code>{_mmss(kalan_genel)}</code>\n"
            f"Toplam bekleme havuzu: <code>{bekleme}</code> numara")


def harita_metni():
    yasak = yasakli_numaralar()
    tablo = {}
    for anahtar in list(STOK):
        p, d = anahtar.split("|")
        s = _say(p, d, yasak)
        if s:
            tablo.setdefault(p, {}).setdefault(d, [0, 0])[0] = s
    for anahtar, nums in list(BEKLEME.items()):
        p, d = anahtar.split("|")
        b = sum(1 for n in nums if n not in yasak)
        if b:
            tablo.setdefault(p, {}).setdefault(d, [0, 0])[1] = b
    satirlar = []
    for p in sorted(tablo):
        ulkeler = []
        for d, (s, b) in sorted(tablo[p].items(), key=lambda x: -x[1][0]):
            ad = ULKE.get(d, ("XX", "Bilinmeyen", "🌍", ""))[1]
            ulkeler.append(f"{ad} {s}" + (f" (+{b} bekleme)" if b else ""))
        satirlar.append(f"{plat_emoji(p)} <b>{html.escape(plat_ad(p))}</b>\n   " + html.escape(", ".join(ulkeler)))
    govde = "\n".join(satirlar) or "Stok ve bekleme havuzu boş"
    if len(govde) > 3300:
        govde = govde[:3300] + "\n…"
    return "<b>🗺 Ülke → Kategori</b>\n━━━━━━━━━━━━━━━━━━\n" + govde


def yasakli_numaralar():
    y = set(KULLANILAN)
    y.update(n for n, a in ATAMA.items() if a.get("aktif"))
    return y


def adaylar(plat, dial, haric=(), yasak=None):
    simdi = time.time()
    if yasak is None:
        yasak = yasakli_numaralar()
    if haric:
        yasak = yasak | set(haric)
    liste = [(ts, n) for n, ts in STOK.get(f"{plat}|{dial}", {}).items()
             if n not in yasak and simdi - ts < STOK_OMUR]
    liste.sort(reverse=True)
    return [n for _, n in liste]


def _say(plat, dial, yasak):
    simdi = time.time()
    return sum(1 for n, ts in STOK.get(f"{plat}|{dial}", {}).items() if n not in yasak and simdi - ts < STOK_OMUR)


def platform_ozet():
    sonuc = {}
    yasak = yasakli_numaralar()
    for key in list(STOK):
        plat, dial = key.split("|")
        s = _say(plat, dial, yasak)
        if s:
            sonuc[plat] = sonuc.get(plat, 0) + s
    return dict(sorted(sonuc.items(), key=lambda x: -x[1]))


def ulke_ozet(plat):
    sonuc = []
    yasak = yasakli_numaralar()
    for key in list(STOK):
        p, dial = key.split("|")
        if p == plat:
            s = _say(p, dial, yasak)
            if s:
                sonuc.append((dial, s))
    return sorted(sonuc, key=lambda x: -x[1])


def temizlik():
    simdi = time.time()
    for key in list(STOK):
        STOK[key] = {n: ts for n, ts in STOK[key].items() if simdi - ts < STOK_OMUR}
        if not STOK[key]:
            del STOK[key]
    for n in [n for n, ts in KULLANILAN.items() if simdi - ts > KULLANILAN_SURE]:
        del KULLANILAN[n]
    for n in [n for n, a in ATAMA.items() if not a.get("aktif") and simdi - a.get("ts", 0) > KULLANILAN_SURE]:
        del ATAMA[n]
    for gid in [g for g, v in TOPLU.items() if simdi - v["ts"] > 3600]:
        del TOPLU[gid]
    mevcut = {n for v in STOK.values() for n in v}
    STAT["manuel"] = [n for n in STAT.get("manuel", []) if n in mevcut]
    kirli()


try:
    _imza = inspect.signature(InlineKeyboardButton.__init__).parameters
    STIL_DESTEK = "icon_custom_emoji_id" in _imza and "style" in _imza
except Exception:
    STIL_DESTEK = False
PREMIUM_BTN = {"acik": True}

BALINA = '🐋'
ZARF = '✉️'
UZAY = '👾'
ANAHTAR = '🔑'
GULEN = '🤗'
ATES = '🔥'

IK = {"numara": "6109196412799423039", "stok": "5116110535565247270", "live": "6109147226833949659",
      "yardim": "6312204424366266285", "lider": "5891204394208206340", "admin": "6003823573490210089",
      "kod": "5197269100878907942", "kanal": "5453957997418004470", "owner": "6109432382597632902",
      "geri": "5321334093126842469"}


def btn(text, cb=None, url=None, copy=None, emoji="", eid="", stil=None):
    # Renksiz buton + normal emoji (premium emoji ve buton rengi kapalı)
    kw = {"text": f"{emoji} {text}".strip()}
    if cb is not None:
        kw["callback_data"] = cb
    elif url:
        kw["url"] = url
    elif copy is not None:
        kw["copy_text"] = CopyTextButton(str(copy))
    return InlineKeyboardButton(**kw)


def kb(*satirlar):
    return InlineKeyboardMarkup([list(s) for s in satirlar if s])


def strip_markup(markup):
    if markup is None:
        return None
    satirlar = []
    for row in markup.inline_keyboard:
        yeni = []
        for b in row:
            k = {"text": b.text}
            if b.callback_data is not None:
                k["callback_data"] = b.callback_data
            elif b.url:
                k["url"] = b.url
            elif getattr(b, "copy_text", None):
                k["copy_text"] = b.copy_text
            yeni.append(InlineKeyboardButton(**k))
        satirlar.append(yeni)
    return InlineKeyboardMarkup(satirlar)


def sade_metin(t):
    return re.sub(r"<tg-emoji[^>]*>(.*?)</tg-emoji>", r"\1", t or "", flags=re.S)


async def _guvenli(cagri, text, markup):
    try:
        return await cagri(text, markup)
    except BadRequest as e:
        m = str(e).lower()
        if "not modified" in m:
            return None
        if any(k in m for k in ("too old", "query id", "not found", "chat not found", "can't be edited")):
            raise
        if any(k in m for k in ("icon", "emoji", "style", "button")):
            PREMIUM_BTN["acik"] = False
            log.warning(f"Premium buton/emoji reddedildi, düz moda geçildi: {e}")
        return await cagri(sade_metin(text), strip_markup(markup))


async def gonder(bot, chat_id, text, markup=None):
    return await _guvenli(
        lambda t, k: bot.send_message(chat_id, t, parse_mode="HTML", reply_markup=k,
                                      disable_web_page_preview=True), text, markup)


async def duzenle(q, text, markup=None):
    try:
        return await _guvenli(
            lambda t, k: q.edit_message_text(t, parse_mode="HTML", reply_markup=k,
                                             disable_web_page_preview=True), text, markup)
    except BadRequest:
        try:
            return await gonder(q.get_bot(), q.message.chat_id, text, markup)
        except Exception as e:
            log.warning(f"duzenle yedek gönderim hatası: {e}")


async def mesaj_duzenle(bot, chat_id, mid, text, markup=None):
    try:
        return await _guvenli(
            lambda t, k: bot.edit_message_text(t, chat_id=chat_id, message_id=mid, parse_mode="HTML",
                                               reply_markup=k, disable_web_page_preview=True), text, markup)
    except Exception as e:
        log.info(f"mesaj_duzenle: {e}")


async def uyari(q, text):
    try:
        await q.answer(text, show_alert=True)
    except Exception:
        try:
            await q.message.reply_text(text)
        except Exception:
            pass


def kart_numara(dial, iso, plat, gosterim):
    return (f"╭──────{BALINA}──────╮\n"
            f"  {bayrak_tag(dial)} <b>#{iso}</b> {plat_tag(plat)} {gosterim} ┨{ZARF}\n"
            f"╰──────❄️──────╯")


def kart_otp(dial, iso, plat, maskeli, kod):
    return (f"╭──────{BALINA}──────╮\n"
            f"  {bayrak_tag(dial)}#{iso} {plat_tag(plat)} {maskeli}┨{UZAY}\n"
            f"  {ANAHTAR} O T P : <code>{html.escape(str(kod))}</code> {GULEN}\n"
            f"╰──────{ATES}──────╯")


def kalan_str(bitis):
    s = max(0, int(bitis - time.time()))
    return f"{s // 60:02d}:{s % 60:02d}"


def numara_metni(num, a, durum="bekle"):
    dial, iso, ulke, _, _ = ulke_bul(num)
    plat = a["plat"]
    ust = ("<b>📲 Numaran hazır</b>" if durum == "bekle" else
           "<b>✅ Kod geldi</b>" if durum == "kod" else
           "<b>⌛ Süre doldu</b>" if durum == "sure" else
           "<b>❌ İptal edildi</b>" if durum == "iptal" else "<b>↩️ Yeni numara alındı</b>")
    govde = (f"{ust}\n\n{kart_numara(dial, iso, plat, '<code>+' + num + '</code>')}\n\n"
             f"📱 <b>Platform:</b> {html.escape(plat_ad(plat))}\n"
             f"🌍 <b>Ülke:</b> {html.escape(ulke)} (+{dial})\n")
    if durum == "bekle":
        govde += (f"⏳ <b>Durum:</b> Kod bekleniyor (<code>{kalan_str(a['bitis'])}</code>)\n\n"
                  f"💡 Numarayı uygulamaya gir kod gelince buraya düşer")
    elif durum == "kod":
        govde += f"🔑 <b>Kod:</b> <code>{html.escape(str(a.get('son_kod', '')))}</code>\n\n💡 Yeni numara için <b>Numara Yenile</b>'ye bas"
    return govde


def numara_kb(num, a, durum="bekle"):
    plat, dial = a["plat"], a["dial"]
    if durum == "bekle":
        return kb(
            [btn("Numarayı Kopyala", copy="+" + num, emoji="📋", eid=IK["kod"], stil="success")],
            [btn("İptal Et", cb=f"ip:{num}", emoji="❌", stil="danger"),
             btn("Numara Yenile", cb=f"yn:{num}", emoji="🔄", stil="primary")],
            [btn("Ülkelere Dön", cb=f"pn:{plat}", emoji="⬅️"), btn("Ana Menü", cb="mn", emoji="🏠")],
            [btn("OTP Grubu", url=OTP_LINK, emoji="📢", eid=IK["kanal"])])
    if durum == "kod":
        return kb(
            [btn("Numara Yenile", cb=f"yn:{num}", emoji="🔄", stil="primary")],
            [btn("Ülkelere Dön", cb=f"pn:{plat}", emoji="⬅️"), btn("Ana Menü", cb="mn", emoji="🏠")])
    return kb(
        [btn("Yeni Numara Al", cb=f"al:{plat}:{dial
        }", emoji="📲", eid=IK["numara"], stil="success")],
        [btn("Ana Menü", cb="mn", emoji="🏠")])


def admin_mi(uid):
    return uid in ADMINS


def son_kod_sayisi(dk=30):
    es = time.time() - dk * 60
    return sum(1 for t in TRAFIK if t[0] >= es)


def ana_metin():
    ozet = platform_ozet()
    return (f"<b>✨ {BOT_ADI}</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"📲 Platformu seç numaranı al kod gelince direkt burada gör\n\n"
            f"📦 <b>Aktif stok:</b> <code>{sum(ozet.values())}</code> numara\n"
            f"📱 <b>Platform:</b> <code>{len(ozet)}</code>   ⚡ <b>Son 30 dk:</b> <code>{son_kod_sayisi()}</code> kod\n\n"
            f"👨‍💻 Yapımcı: {KURUCU}")


def ana_kb(uid):
    satirlar = [
        [btn("Numara Al", cb="na", emoji="📲", eid=IK["numara"], stil="success"),
         btn("Aktif Stoklar", cb="stok", emoji="📦", eid=IK["stok"], stil="primary")],
        [btn("Live Trafik", cb="live", emoji="📊", eid=IK["live"], stil="primary"),
         btn("Liderlik", cb="lider", emoji="👑", eid=IK["lider"], stil="danger")],
        [btn("Yardım", cb="yardim", emoji="❓", eid=IK["yardim"], stil="success"),
         btn("OTP Grubu", url=OTP_LINK, emoji="📢", eid=IK["kanal"])],
    ]
    if admin_mi(uid):
        satirlar.append([btn("Yönetim Paneli", cb="adm", emoji="🔧", eid=IK["admin"], stil="primary")])
    return kb(*satirlar)


def platform_sayfasi():
    ozet = platform_ozet()
    if not ozet:
        return ("<b>📲 Numara Al</b>\n\n🚫 Şu an stokta numara yok\nBiraz sonra <b>Yenile</b>'ye bas",
                kb([btn("Yenile", cb="na", emoji="🔄", stil="primary")], [btn("Ana Menü", cb="menu", emoji="🏠")]))
    dugmeler = [btn(f"{plat_ad(p)} ({s})", cb=f"pl:{p}", emoji=plat_emoji(p),
                    eid=(PLATFORMLAR.get(p, ("", "", ""))[2] or ""), stil="primary") for p, s in ozet.items()]
    satirlar = [dugmeler[i:i + 2] for i in range(0, len(dugmeler), 2)]
    satirlar.append([btn("Yenile", cb="na", emoji="🔄"), btn("Ana Menü", cb="menu", emoji="🏠")])
    return ("<b>📲 Numara Al</b>\n\nHangi platformdan numara istiyorsun", kb(*satirlar))


def ulke_sayfasi(plat, toplu=False):
    liste = ulke_ozet(plat)
    baslik = f"<b>{plat_emoji(plat)} {html.escape(plat_ad(plat))}</b>"
    if not liste:
        return (f"{baslik}\n\n🚫 Bu platformda şu an numara yok",
                kb([btn("Yenile", cb=f"pl:{plat}", emoji="🔄"), btn("Platformlar", cb="na", emoji="⬅️")]))
    dugmeler = []
    for dial, s in liste[:30]:
        _, ad, bay, _ = ULKE.get(dial, ("XX", "Bilinmeyen", "🌍", ""))
        dugmeler.append(btn(f"{bay} {ad} ({s})", cb=f"{'tl' if toplu else 'al'}:{plat}:{dial}", stil="success" if toplu else "primary"))
    satirlar = [dugmeler[i:i + 2] for i in range(0, len(dugmeler), 2)]
    satirlar.append([btn("Yenile", cb=f"tp:{plat}" if toplu else f"pl:{plat}", emoji="🔄"), btn("Platformlar", cb="na", emoji="⬅️")])
    satirlar.append([btn("Tekli Al", cb=f"pl:{plat}", emoji="📲") if toplu else btn(f"Toplu Al ({TOPLU_SAYI})", cb=f"tp:{plat}", emoji="📦", stil="success"),
                     btn("Ana Menü", cb="menu", emoji="🏠")])
    if toplu:
        return (f"{baslik}\n\n📦 <b>Toplu Al</b>: ülkeni seç, tek seferde <code>{TOPLU_SAYI}</code> numara verilir "
                f"hangisine kod gelirse sana düşer", kb(*satirlar))
    return (f"{baslik}\n\n🌍 Ülkeni seç (parantezdeki sayı hazır numara)", kb(*satirlar))


def stok_sayfasi():
    satir = []
    for p, s in platform_ozet().items():
        n_ulke = len(ulke_ozet(p))
        satir.append(f"{plat_emoji(p)} <b>{html.escape(plat_ad(p))}</b> — <code>{s}</code> numara · {n_ulke} ülke")
    govde = "\n".join(satir) if satir else "🚫 Şu an stok yok"
    return (f"<b>📦 Aktif Stoklar</b>\n━━━━━━━━━━━━━━━━━━\n{govde}",
            kb([btn("Yenile", cb="stok", emoji="🔄"), btn("Numara Al", cb="na", emoji="📲", stil="success")],
               [btn("Ana Menü", cb="menu", emoji="🏠")]))


def live_sayfasi():
    es = time.time() - 1800
    son = [t for t in TRAFIK if t[0] >= es]
    pl, ul = {}, {}
    for _, iso, ulke, plat, _m in son:
        pl[plat] = pl.get(plat, 0) + 1
        ul[ulke] = ul.get(ulke, 0) + 1
    p_satir = "\n".join(f"{plat_emoji(p)} {html.escape(plat_ad(p))}: <code>{s}</code>"
                        for p, s in sorted(pl.items(), key=lambda x: -x[1])[:6]) or "—"
    u_satir = "\n".join(f"🌍 {html.escape(u)}: <code>{s}</code>"
                        for u, s in sorted(ul.items(), key=lambda x: -x[1])[:6]) or "—"
    son5 = "\n".join(f"<code>{datetime.fromtimestamp(t[0], TR_TZ).strftime('%H:%M')}</code> "
                     f"{plat_emoji(t[3])} {t[4]}" for t in list(son)[-5:][::-1]) or "—"
    return (f"<b>📊 Live Trafik</b> <i>(son 30 dk)</i>\n━━━━━━━━━━━━━━━━━━\n"
            f"⚡ Toplam kod: <code>{len(son)}</code>\n\n<b>Platformlar</b>\n{p_satir}\n\n"
            f"<b>Ülkeler</b>\n{u_satir}\n\n<b>Son kodlar</b>\n{son5}",
            kb([btn("Yenile", cb="live", emoji="🔄"), btn("Ana Menü", cb="menu", emoji="🏠")]))


def lider_sayfasi():
    sirali = sorted(KULLANICI.items(), key=lambda x: -x[1].get("kod", 0))[:10]
    sirali = [(u, d) for u, d in sirali if d.get("kod", 0) > 0]
    madalya = ["🥇", "🥈", "🥉"] + ["🔹"] * 7
    satir = []
    for i, (u, d) in enumerate(sirali):
        ad = html.escape((d.get("ad") or "Kullanıcı")[:18])
        satir.append(f"{madalya[i]} {ad} — <code>{d.get('kod', 0)}</code> kod")
    return (f"<b>👑 Liderlik Tablosu</b>\n━━━━━━━━━━━━━━━━━━\n" + ("\n".join(satir) or "Henüz kimse kod almadı"),
            kb([btn("Ana Menü", cb="menu", emoji="🏠")]))


YARDIM = (f"<b>❓ Yardım</b>\n━━━━━━━━━━━━━━━━━━\n"
          "1️⃣ <b>Numara Al</b>'a bas platformu ve ülkeyi seç\n"
          "2️⃣ Gelen numarayı uygulamaya yaz ve kod iste\n"
          "3️⃣ Kod gelince bot sana kendisi yazar <b>KODU KOPYALA</b> ile al\n"
          "4️⃣ Kod gelmezse <b>Numara Yenile</b> ile yeni numara al\n\n"
          f"⏱ Numara {NUMARA_SURE // 60} dakika senin kalır süre dolunca serbest kalır\n"
          f"👨‍💻 Destek: {KURUCU}")


async def eski_karti_kapat(bot, num, durum, hariç_mid=None):
    a = ATAMA.get(num)
    if not a or not a.get("mid") or a["mid"] == hariç_mid:
        return
    await mesaj_duzenle(bot, a["chat"], a["mid"], numara_metni(num, a, durum), numara_kb(num, a, durum))


async def numara_ver(q, uid, plat, dial, eski=None, yeni_mesaj=False):
    aday = adaylar(plat, dial, haric=(eski,) if eski else ())
    if not aday:
        return await uyari(q, "⚠️ Bu kategoride şu an numara yok biraz sonra tekrar dene")
    gor = GORULEN.setdefault(uid, {}).setdefault(f"{plat}|{dial}", [])
    yeni_aday = [n for n in aday if n not in gor]
    if not yeni_aday:
        gor.clear()
        yeni_aday = aday
    num = yeni_aday[0]
    gor.append(num)
    simdi = time.time()
    onceki = AKTIF.get(uid)
    if onceki and onceki in ATAMA:
        ATAMA[onceki]["aktif"] = False
    if eski:
        if eski in ATAMA:
            ATAMA[eski]["aktif"] = False
    ATAMA[num] = {"uid": uid, "plat": plat, "dial": dial, "ts": simdi, "bitis": simdi + NUMARA_SURE,
                  "aktif": True, "chat": q.message.chat_id, "mid": q.message.message_id, "kod": 0}
    AKTIF[uid] = num
    STAT["toplam_numara"] = STAT.get("toplam_numara", 0) + 1
    u = KULLANICI.setdefault(str(uid), {"ad": "", "un": "", "kayit": simdi, "kod": 0, "numara": 0})
    u["numara"] = u.get("numara", 0) + 1
    kirli()
    try:
        await q.answer()
    except Exception:
        pass
    if yeni_mesaj:
        m = await gonder(q.get_bot(), q.message.chat_id, numara_metni(num, ATAMA[num]), numara_kb(num, ATAMA[num]))
        if m is not None:
            ATAMA[num]["mid"] = m.message_id
        yeni_mid = ATAMA[num].get("mid")
    else:
        await duzenle(q, numara_metni(num, ATAMA[num]), numara_kb(num, ATAMA[num]))
        yeni_mid = q.message.message_id
    if onceki and onceki != num and onceki != eski:
        await eski_karti_kapat(q.get_bot(), onceki, "yeni", hariç_mid=yeni_mid)


async def numara_iptal(q, uid, num):
    a = ATAMA.get(num)
    if not a or a.get("uid") != uid:
        return await uyari(q, "⚠️ Bu numara sana ait değil")
    a["aktif"] = False
    if AKTIF.get(uid) == num:
        AKTIF.pop(uid, None)
    KULLANILAN.pop(num, None)
    kirli()
    try:
        await q.answer("İptal edildi")
    except Exception:
        pass
    await duzenle(q, numara_metni(num, a, "iptal"), numara_kb(num, a, "iptal"))


def toplu_metni(g, durum="bekle"):
    dial, plat = g["dial"], g["plat"]
    _, iso, ulke, _, _ = ulke_bul(dial)
    ust = ("<b>📦 Toplu numaralar hazır</b>" if durum == "bekle" else
           "<b>✅ Hepsine kod geldi</b>" if durum == "kod" else
           "<b>⌛ Süre doldu</b>" if durum == "sure" else
           "<b>❌ İptal edildi</b>" if durum == "iptal" else "<b>↩️ Yeni toplu alındı</b>")
    satir = []
    for i, n in enumerate(g["nums"], 1):
        goster = maskele(n) if TOPLU_MASKE else "+" + n
        kod = g["kodlar"].get(n)
        if kod:
            satir.append(f"{i}. ✅ <code>{goster}</code> → 🔑 <code>{html.escape(str(kod))}</code>")
        else:
            satir.append(f"{i}. ⏳ <code>{goster}</code>")
    govde = (f"{ust}\n\n{bayrak_tag(dial)} <b>#{iso}</b> {plat_tag(plat)}\n" + "\n".join(satir) +
             f"\n\n📱 <b>Platform:</b> {html.escape(plat_ad(plat))}\n🌍 <b>Ülke:</b> {html.escape(ulke)} (+{dial})\n")
    if durum == "bekle":
        govde += (f"⏳ <b>Kalan:</b> <code>{kalan_str(g['bitis'])}</code>\n\n"
                  f"💡 Numarayı butondan kopyala uygulamaya gir hangisine kod gelirse burada ve ayrı mesajla düşer")
    return govde


def toplu_kb(gid, g, durum="bekle"):
    yeni = btn("Yeni Toplu", cb=f"tl:{g['plat']}:{g['dial']}", emoji="🔄", stil="primary")
    if durum == "bekle":
        dugme = []
        for i, n in enumerate(g["nums"], 1):
            goster = maskele(n) if TOPLU_MASKE else "+" + n
            dugme.append(btn(f"{i}. {goster}", copy="+" + n, emoji="📋", stil=None if n in g["kodlar"] else "success"))
        satirlar = [dugme[i:i + 2] for i in range(0, len(dugme), 2)]
        satirlar.append([btn("İptal Et", cb=f"tx:{gid}", emoji="❌", stil="danger"), yeni])
        satirlar.append([btn("Ana Menü", cb="mn", emoji="🏠"), btn("OTP Grubu", url=OTP_LINK, emoji="📢", eid=IK["kanal"])])
        return kb(*satirlar)
    return kb([btn("Yeni Toplu Al", cb=f"tl:{g['plat']}:{g['dial']}", emoji="📦", stil="success")],
              [btn("Ana Menü", cb="mn", emoji="🏠")])


async def toplu_ver(q, uid, plat, dial, yeni_mesaj=False):
    aday = adaylar(plat, dial)
    if not aday:
        return await uyari(q, "⚠️ Bu kategoride şu an numara yok biraz sonra tekrar dene")
    gor = GORULEN.setdefault(uid, {}).setdefault(f"{plat}|{dial}", [])
    taze = [n for n in aday if n not in gor]
    if len(taze) < min(TOPLU_SAYI, len(aday)):
        gor.clear()
        taze = aday
    secilen = taze[:TOPLU_SAYI]
    gor.extend(secilen)
    simdi = time.time()
    eski_gid = TOPLU_AKTIF.get(uid)
    eski_g = TOPLU.get(eski_gid) if eski_gid else None
    if eski_g:
        for n in eski_g["nums"]:
            a = ATAMA.get(n)
            if a and a.get("toplu") == eski_gid and a.get("aktif"):
                a["aktif"] = False
    gid = f"{uid}_{int(simdi * 1000)}"
    g = {"uid": uid, "chat": q.message.chat_id, "mid": q.message.message_id, "plat": plat, "dial": dial,
         "nums": secilen, "kodlar": {}, "ts": simdi, "bitis": simdi + NUMARA_SURE}
    TOPLU[gid] = g
    TOPLU_AKTIF[uid] = gid
    for n in secilen:
        ATAMA[n] = {"uid": uid, "plat": plat, "dial": dial, "ts": simdi, "bitis": g["bitis"], "aktif": True,
                    "chat": g["chat"], "mid": g["mid"], "kod": 0, "toplu": gid}
    STAT["toplam_numara"] = STAT.get("toplam_numara", 0) + len(secilen)
    u = KULLANICI.setdefault(str(uid), {"ad": "", "un": "", "kayit": simdi, "kod": 0, "numara": 0})
    u["numara"] = u.get("numara", 0) + len(secilen)
    kirli()
    try:
        await q.answer()
    except Exception:
        pass
    if yeni_mesaj:
        m = await gonder(q.get_bot(), q.message.chat_id, toplu_metni(g), toplu_kb(gid, g))
        if m is not None:
            g["mid"] = m.message_id
            for n in secilen:
                ATAMA[n]["mid"] = m.message_id
    else:
        await duzenle(q, toplu_metni(g), toplu_kb(gid, g))
    if eski_g and eski_g["mid"] != g["mid"]:
        await mesaj_duzenle(q.get_bot(), eski_g["chat"], eski_g["mid"], toplu_metni(eski_g, "yeni"), toplu_kb(eski_gid, eski_g, "yeni"))


async def toplu_iptal(q, uid, gid):
    g = TOPLU.get(gid)
    if not g or g["uid"] != uid:
        return await uyari(q, "⚠️ Bu toplu alım sana ait değil")
    for n in g["nums"]:
        a = ATAMA.get(n)
        if a and a.get("toplu") == gid:
            a["aktif"] = False
        KULLANILAN.pop(n, None)
    kirli()
    try:
        await q.answer("İptal edildi")
    except Exception:
        pass
    await duzenle(q, toplu_metni(g, "iptal"), toplu_kb(gid, g, "iptal"))


_TLS = threading.local()


def api_cek(url):
    sess = getattr(_TLS, "s", None)
    if sess is None:
        sess = _TLS.s = requests.Session()
    try:
        r = sess.get(url, timeout=(5, 10))
    except requests.exceptions.Timeout:
        raise RuntimeError("zaman aşımı") from None
    except Exception:
        raise RuntimeError("bağlantı hatası") from None
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    try:
        return r.json()
    except Exception:
        raise RuntimeError("geçersiz yanıt") from None


_SON_HASH = {}


def api_cek_hizli(url):
    sess = getattr(_TLS, "s", None)
    if sess is None:
        sess = _TLS.s = requests.Session()
    try:
        r = sess.get(url, timeout=(5, 10))
    except requests.exceptions.Timeout:
        raise RuntimeError("zaman aşımı") from None
    except Exception:
        raise RuntimeError("bağlantı hatası") from None
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    h = zlib.crc32(r.content)
    simdi = time.time()
    onceki = _SON_HASH.get(url)
    if onceki and onceki[0] == h and simdi - onceki[1] < 30:
        return None
    try:
        veri = r.json()
    except Exception:
        raise RuntimeError("geçersiz yanıt") from None
    _SON_HASH[url] = (h, simdi)
    return veri


NUMARA_ANAHTAR = ["number", "phone", "tel", "hat", "gsm", "1", "numara", "gsm_no", "num", "phone_number", "msisdn", "to", "recipient"]
MESAJ_ANAHTAR = ["message", "sms", "text", "icerik", "2", "msg", "content", "body", "sms_text", "message_text", "mesaj", "otp", "code", "kod"]


def satirlari_al(json_data):
    liste = None
    if isinstance(json_data, list):
        liste = json_data
    elif isinstance(json_data, dict):
        for v in json_data.values():
            if isinstance(v, list):
                liste = v
                break
        if liste is None and isinstance(json_data.get("data"), dict):
            for v in json_data["data"].values():
                if isinstance(v, list):
                    liste = v
                    break
    if liste is None:
        return None
    sonuc = []
    for row in liste:
        no, msg, ham = "", "", ""
        if isinstance(row, dict):
            for k in NUMARA_ANAHTAR:
                if row.get(k):
                    no = str(row[k]).strip()
                    break
            for k in MESAJ_ANAHTAR:
                if row.get(k):
                    msg = str(row[k])
                    break
            if not msg:
                uzun = [str(v) for k2, v in row.items() if isinstance(v, str) and v.strip() and digits(v) != no and k2 not in ("platform", "cli", "service")]
                msg = max(uzun, key=len) if uzun else ""
            ham = str(row.get("platform") or row.get("cli") or row.get("service") or "")
        elif isinstance(row, (list, tuple)) and len(row) >= 2:
            no = str(row[1]).strip()
            msg = str(row[2]) if len(row) > 2 else ""
        elif isinstance(row, str):
            no = row.strip()
        no = digits(no)
        if no:
            sonuc.append((no, msg, ham))
    return sonuc


def _satir_kimlik(num, msg):
    return f"{num}|{zlib.crc32(msg.encode('utf-8', 'ignore')):x}"


SON_GORULME = {}
_GOREVLER = set()


def _arka(coro):
    t = asyncio.get_running_loop().create_task(coro)
    _GOREVLER.add(t)
    t.add_done_callback(_GOREVLER.discard)


async def _otp_guvenli(app, plat, num, kod, metin):
    try:
        await otp_isle(app, plat, num, kod, metin)
    except Exception as e:
        log.error(f"otp_isle hatası: {e}", exc_info=True)


async def _teslim(bot, chat_id, govde, markup, deneme=5):
    for i in range(deneme):
        try:
            return await gonder(bot, chat_id, govde, markup)
        except Forbidden:
            log.warning(f"Kullanıcı {chat_id} botu engellemiş, kod iletilemedi")
            return None
        except RetryAfter as e:
            ra = getattr(e, "retry_after", 1)
            await asyncio.sleep((ra.total_seconds() if hasattr(ra, "total_seconds") else float(ra)) + 0.5)
        except Exception as e:
            log.warning(f"Kod gönderme denemesi {i + 1}/{deneme} başarısız ({chat_id}): {type(e).__name__}")
            await asyncio.sleep(0.7 * (i + 1))
    log.error(f"Kod {chat_id} kullanıcısına {deneme} denemede de iletilemedi")
    return None


async def api_dongu(app, api):
    ad = api["name"]
    ilk_tarama = True
    onceki = set()
    APIDURUM[ad] = {"ok": None, "ozet": "bekleniyor", "zaman": 0, "ard_hata": 0, "alarm": False}
    while True:
        d = APIDURUM[ad]
        try:
            data = await asyncio.wait_for(asyncio.to_thread(api_cek_hizli, api["url"]), timeout=25)
            if data is None:
                d.update(ok=True, zaman=time.time(), ard_hata=0)
                await asyncio.sleep(API_POLL_SANIYE)
                continue
            satirlar = satirlari_al(data)
            if satirlar is None:
                raise RuntimeError(f"beklenmeyen format ({type(data).__name__})")
            simdi = time.time()
            yeni_set = set()
            for i, (num, msg, ham) in enumerate(reversed(satirlar)):
                if len(num) < 7 or len(msg.strip()) <= 2:
                    continue
                rid = _satir_kimlik(num, msg)
                c = ROWCACHE.get(rid)
                if c is None:
                    plat = platform_bul(ham, msg)
                    kod = kod_ayikla(msg)
                    c = (f"{plat}|{ulke_bul(num)[0]}", plat, kod)
                    ROWCACHE[rid] = c
                    if kod:
                        kimlik = f"{num}_{kod}"
                        if kimlik not in KOD_ZAMAN:
                            KOD_ZAMAN[kimlik] = 0 if ilk_tarama else simdi
                            if not ilk_tarama:
                                dial, iso, ulke, _, _ = ulke_bul(num)
                                TRAFIK.append((simdi, iso, ulke, plat, maskele(num)))
                if not ilk_tarama and c[2] and rid not in onceki and len(satirlar) - 1 - i < 60:
                    t0 = SON_GORULME.get(rid)
                    if t0 is not None and simdi - t0 > 8:
                        kimlik = f"{num}_{c[2]}"
                        KOD_ZAMAN[kimlik] = simdi
                        GONDERILEN.discard(kimlik)
                SON_GORULME[rid] = simdi
                yeni_set.add(rid)
                if num not in KULLANILAN and num not in STOK.get(c[0], {}):
                    BEKLEME.setdefault(c[0], {})[num] = simdi + i * 1e-6
                if i % 2000 == 1999:
                    await asyncio.sleep(0)
            onceki = yeni_set
            kirli()
            aktif = {n for n, a in ATAMA.items()
                     if (a.get("aktif") and simdi <= a["bitis"]) or a.get("izle_bitis", 0) > simdi}
            if aktif:
                for num, msg, ham in satirlar:
                    if num not in aktif or len(msg.strip()) <= 2:
                        continue
                    c = ROWCACHE.get(_satir_kimlik(num, msg))
                    if not c or not c[2]:
                        continue
                    kimlik = f"{num}_{c[2]}"
                    a = ATAMA[num]
                    if kimlik in GONDERILEN or KOD_ZAMAN.get(kimlik, 0) < a["ts"]:
                        continue
                    GONDERILEN.add(kimlik)
                    aktif.discard(num)
                    log.info(f"Kod yakalandı, kullanıcıya gönderiliyor: {num} · {c[1]} · uid={a['uid']}")
                    _arka(_otp_guvenli(app, c[1], num, c[2], msg))
            for sozluk, limit in ((KOD_ZAMAN, 100000), (ROWCACHE, 300000), (SON_GORULME, 300000)):
                if len(sozluk) > limit:
                    for k in list(sozluk)[: len(sozluk) - limit]:
                        sozluk.pop(k, None)
            if len(GONDERILEN) > 9000:
                GONDERILEN.clear()
            ilk_tarama = False
            d.update(ok=True, ozet=f"{len(satirlar)} kayıt", zaman=time.time(), ard_hata=0)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            yazi = "zaman aşımı" if isinstance(e, asyncio.TimeoutError) else f"{type(e).__name__}: {str(e)[:90]}"
            d.update(ok=False, ozet=yazi, zaman=time.time(), ard_hata=d["ard_hata"] + 1)
            if d["ard_hata"] in (1, 30) or d["ard_hata"] % 300 == 0:
                log.warning(f"API hatası ({ad}): {yazi} · art arda {d['ard_hata']}. deneme")
        await asyncio.sleep(API_POLL_SANIYE)


async def otp_isle(app, plat, num, kod, metin):
    a = ATAMA[num]
    uid = a["uid"]
    dial, iso, ulke, _, _ = ulke_bul(num)
    maskeli = maskele(num)
    kopya = kopya_metni(kod)
    a["kod"] = 1
    a["son_kod"] = str(kod)
    a["aktif"] = False
    a["izle_bitis"] = time.time() + IZLE_SURE
    KULLANILAN[num] = time.time()
    for anahtar in [k for k, v in STOK.items() if num in v]:
        STOK[anahtar].pop(num, None)
        if not STOK[anahtar]:
            del STOK[anahtar]
    for anahtar in [k for k, v in BEKLEME.items() if num in v]:
        BEKLEME[anahtar].pop(num, None)
        if not BEKLEME[anahtar]:
            del BEKLEME[anahtar]
    if AKTIF.get(uid) == num:
        AKTIF.pop(uid, None)
    STAT["toplam_kod"] = STAT.get("toplam_kod", 0) + 1
    u = KULLANICI.setdefault(str(uid), {"ad": "", "un": "", "kayit": time.time(), "kod": 0, "numara": 0})
    u["kod"] = u.get("kod", 0) + 1
    kirli()

    govde = kart_otp(dial, iso, plat, maskeli, kod) + f"\n\n📱 <b>{html.escape(plat_ad(plat))}</b> · ⏰ {simdi_str()}"
    temiz = sms_temizle(metin)
    if temiz:
        govde += f"\n<i>{html.escape(temiz[:160])}</i>"
    dm_kb = kb(
        [btn("KODU KOPYALA", copy=kopya, emoji="🔑", eid=IK["kod"], stil="success")],
        [btn("Yeni Numara", cb=f"yd:{num}", emoji="🔄", stil="primary"),
         btn("Ana Menü", cb="mn", emoji="🏠")],
        [btn("Owner", url=f"https://t.me/{KURUCU.lstrip('@')}", emoji="👑", eid=IK["owner"], stil="danger")])
    await _teslim(app.bot, uid, govde, dm_kb)
    gid = a.get("toplu")
    g = TOPLU.get(gid) if gid else None
    if g:
        g["kodlar"][num] = str(kod)
        durum = "kod" if all(n in g["kodlar"] for n in g["nums"]) else "bekle"
        await mesaj_duzenle(app.bot, g["chat"], g["mid"], toplu_metni(g, durum), toplu_kb(gid, g, durum))
    elif a.get("mid") and not gid:
        await mesaj_duzenle(app.bot, a["chat"], a["mid"], numara_metni(num, a, "kod"), numara_kb(num, a, "kod"))

    if OTP_GRUP_ID and GRUP_Q is not None:
        grup_kb = kb(
            [btn("KODU KOPYALA", copy=kopya, emoji="🔑", eid=IK["kod"], stil="success")],
            [btn("Owner", url=f"https://t.me/{KURUCU.lstrip('@')}", emoji="👑", eid=IK["owner"], stil="danger"),
             btn("Get Number", url=f"https://t.me/{app.bot.username}", emoji="📲", eid=IK["numara"], stil="success")])
        if GRUP_Q.full():
            try:
                GRUP_Q.get_nowait()
            except Exception:
                pass
        GRUP_Q.put_nowait((OTP_GRUP_ID, kart_otp(dial, iso, plat, maskeli, kod), grup_kb))

    if ADMIN_BILDIRIM and not STAT.get("bildirim_kapali"):
        isim = (u.get("un") and "@" + u["un"]) or u.get("ad") or str(uid)
        for adm in ADMINS:
            try:
                await app.bot.send_message(
                    adm, f"🔓 <b>Kod teslim edildi</b>\n👤 {html.escape(isim)} / <code>{uid}</code>\n"
                         f"📱 {html.escape(plat_ad(plat))} · {bayrak_tag(dial)} {html.escape(ulke)}\n"
                         f"☎️ <code>{maskeli}</code> · ⏰ {simdi_str()}", parse_mode="HTML")
            except Exception:
                pass


async def grup_isci(app):
    while True:
        chat_id, text, markup = await GRUP_Q.get()
        for _ in range(3):
            try:
                await gonder(app.bot, chat_id, text, markup)
                break
            except RetryAfter as e:
                ra = e.retry_after
                await asyncio.sleep((ra.total_seconds() if hasattr(ra, "total_seconds") else float(ra)) + 1)
            except Exception as e:
                log.error(f"Gruba gönderilemedi ({chat_id}): {e}")
                break
        await asyncio.sleep(0.4)


async def admin_bildir(app, text):
    for adm in ADMINS:
        try:
            await app.bot.send_message(adm, text, parse_mode="HTML")
        except Exception:
            pass


async def api_izle(app):
    gorevler = [asyncio.create_task(api_dongu(app, a), name=f"api_{a['name']}") for a in APIS if a.get("enabled", True)]
    for _ in range(40):
        if all(APIDURUM.get(a["name"], {}).get("ok") is not None for a in APIS if a.get("enabled", True)):
            break
        await asyncio.sleep(1)
    try:
        m = await app.bot.get_chat_member(OTP_GRUP_ID, app.bot.id) if OTP_GRUP_ID else None
        grup = f"✅ {m.status}" if m else "kapalı"
    except Exception as e:
        grup = f"❌ {html.escape(str(e))[:80]}"
    satir = [f"{'✅' if d['ok'] else '❌'} <b>{n}:</b> {html.escape(d['ozet'])}" for n, d in APIDURUM.items()]
    await admin_bildir(app, f"📡 <b>{BOT_ADI} başladı</b>\n\n" + "\n".join(satir) +
                       f"\n\n👥 <b>OTP grubu:</b> {grup}\n📦 Stok: <code>{sum(platform_ozet().values())}</code>")
    await asyncio.gather(*gorevler)


async def bakim_dongu(app):
    sayac = 0
    while True:
        await asyncio.sleep(5)
        sayac += 1
        simdi = time.time()
        biten_toplu = {}
        for num, a in list(ATAMA.items()):
            if a.get("aktif") and simdi > a["bitis"]:
                a["aktif"] = False
                if AKTIF.get(a["uid"]) == num:
                    AKTIF.pop(a["uid"], None)
                kirli()
                if a.get("toplu"):
                    biten_toplu[a["toplu"]] = a["uid"]
                    continue
                if a.get("mid"):
                    await mesaj_duzenle(app.bot, a["chat"], a["mid"], numara_metni(num, a, "sure"),
                                        numara_kb(num, a, "sure"))
                try:
                    await app.bot.send_message(
                        a["uid"], f"⏳ <b>Süre doldu</b>\n<code>+{num}</code> numarasına "
                                  f"{NUMARA_SURE // 60} dakika içinde kod gelmedi numara iptal oldu",
                        parse_mode="HTML")
                except Exception:
                    pass
        for gid, uid in biten_toplu.items():
            g = TOPLU.get(gid)
            if not g:
                continue
            await mesaj_duzenle(app.bot, g["chat"], g["mid"], toplu_metni(g, "sure"), toplu_kb(gid, g, "sure"))
            try:
                await app.bot.send_message(
                    uid, f"⏳ <b>Süre doldu</b>\nToplu numaralara {NUMARA_SURE // 60} dakika içinde kod gelmeyenler iptal oldu",
                    parse_mode="HTML")
            except Exception:
                pass
        if sayac % 12 == 0:
            temizlik()
        if DURUM["kirli"] and sayac % 3 == 0:
            try:
                durum_kaydet()
            except Exception as e:
                log.error(f"Durum kaydedilemedi: {e}")


def kullanici_kaydet(user):
    if not user:
        return
    k = KULLANICI.setdefault(str(user.id), {"ad": "", "un": "", "kayit": time.time(), "kod": 0, "numara": 0, "ref_gerek": True})
    k["ad"] = user.full_name or ""
    k["un"] = user.username or ""
    k["son"] = time.time()
    kirli()


def kanal_norm(metin):
    m = str(metin).strip()
    m = re.sub(r"^(https?://)?(t\.me|telegram\.me)/", "", m, flags=re.I).strip("/")
    m = m.lstrip("@").split("?")[0].split("/")[0]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,}", m):
        return None
    return "@" + m


def kanal_kayit(k):
    """Eski kayıt (@kullanıcıadı) ya da yeni kayıt (dict) -> dict"""
    if isinstance(k, dict) and k.get("id") not in (None, "") and k.get("link"):
        return k
    if isinstance(k, str):
        n = kanal_norm(k)
        if n:
            return {"id": n, "ad": n, "link": "https://t.me/" + n[1:], "un": n[1:]}
    return None


async def kanal_eksik(bot, uid):
    if not KANALLAR or admin_mi(uid):
        return []
    if time.time() - KANAL_OK.get(uid, 0) < 3:
        return []
    eksik = []
    for k in list(KANALLAR):
        try:
            m = await bot.get_chat_member(k["id"], uid)
            uye = m.status in ("creator", "administrator", "member") or \
                (m.status == "restricted" and getattr(m, "is_member", False))
            if not uye:
                eksik.append(k)
        except Exception as e:
            log.warning(f"Kanal kontrol edilemedi ({k.get('ad')}): {e}")
    if not eksik:
        KANAL_OK[uid] = time.time()
    return eksik


async def kanal_iste(bot, chat_id, eksik):
    satirlar = [[btn(f"{str(k.get('ad') or 'Kanal')[:30]} Kanalına Katıl", url=k["link"], emoji="📢")] for k in eksik]
    satirlar.append([btn("Katıldım Kontrol Et", cb="kanal_ok", emoji="✅", stil="success")])
    await gonder(bot, chat_id, "<b>📢 Önce kanallara katıl</b>\n\nBotu kullanmak için aşağıdaki kanallara katılman gerekiyor "
                               "katılınca <b>Kontrol Et</b>'e bas", kb(*satirlar))




def ref_gerekli(uid):
    if admin_mi(uid) or STAT.get("ref_kapali"):
        return False
    d = KULLANICI.get(str(uid))
    if not d:
        return False
    return len(d.get("ref_liste", [])) < REF_SAYI


def ref_ekran(bot, uid):
    n = len(KULLANICI.get(str(uid), {}).get("ref_liste", []))
    link = f"https://t.me/{BOT_KULLANICI_ADI}?start={uid}"
    metin = (f"<b>🔒 Botu açmak için {REF_SAYI} kişi davet et</b>\n\n"
             f"📊 <b>İlerleme:</b> <code>{n}/{REF_SAYI}</code>\n\n"
             "1️⃣ Zorunlu kanallara katıldın ✅\n"
             "2️⃣ Aşağıdaki linki arkadaşlarına gönder\n"
             f"3️⃣ {REF_SAYI} kişi linkten girip kanallara katılınca bot tamamen açılır\n\n"
             "💡 <b>Davetin sayılması için</b>\n"
             "• Davet eden sen zorunlu kanallarda olmalısın\n"
             "• Davet edilen kişi botu ilk kez başlatan yeni biri olmalı\n\n"
             f"🔗 <b>Davet linkin</b>\n<code>{link}</code>")
    return metin, kb(
        [btn("Linki Paylaş", url=f"https://t.me/share/url?url={link}", emoji="📤", stil="primary")],
        [btn("Tekrar Kontrol Et", cb="ref_ok", emoji="🔄", stil="success")])


async def ref_iste(bot, chat_id, uid):
    t, k = ref_ekran(bot, uid)
    await gonder(bot, chat_id, t, k)


async def ref_say(bot, uid):
    d = KULLANICI.get(str(uid))
    if not d or not d.get("ref_by") or d.get("ref_sayildi") or STAT.get("ref_kapali"):
        return
    rid = d["ref_by"]
    r = KULLANICI.get(str(rid))
    if rid == uid or not r:
        d["ref_sayildi"] = True
        return
    if await kanal_eksik(bot, rid):
        return
    liste = r.setdefault("ref_liste", [])
    d["ref_sayildi"] = True
    if uid in liste or len(liste) >= REF_SAYI:
        kirli()
        return
    liste.append(uid)
    kirli()
    isim = (d.get("un") and "@" + d["un"]) or d.get("ad") or str(uid)
    try:
        if len(liste) >= REF_SAYI:
            await gonder(bot, rid, f"✅ <b>Yeni davet sayıldı</b>\n👤 {html.escape(isim)}\n📊 <code>{len(liste)}/{REF_SAYI}</code>\n\n"
                                   "🎉 <b>Bot açıldı</b> artık kullanabilirsin", kb([btn("Ana Menü", cb="menu", emoji="🏠", stil="success")]))
        else:
            await gonder(bot, rid, f"✅ <b>Yeni davet sayıldı</b>\n👤 {html.escape(isim)}\n📊 <code>{len(liste)}/{REF_SAYI}</code>")
    except Exception:
        pass


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or user.id in BANLI:
        return
    yeni = str(user.id) not in KULLANICI
    kullanici_kaydet(user)
    if yeni and context.args:
        try:
            rid = int(context.args[0])
            if rid != user.id and str(rid) in KULLANICI:
                KULLANICI[str(user.id)]["ref_by"] = rid
                kirli()
        except Exception:
            pass
    if DURUM["duraklat"] and not admin_mi(user.id):
        return await update.message.reply_text(bakim_metin())
    eksik = await kanal_eksik(context.bot, user.id)
    if eksik:
        return await kanal_iste(context.bot, update.effective_chat.id, eksik)
    await ref_say(context.bot, user.id)
    if ref_gerekli(user.id):
        return await ref_iste(context.bot, update.effective_chat.id, user.id)
    await gonder(context.bot, update.effective_chat.id, ana_metin(), ana_kb(user.id))


async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE, ban=True):
    if not update.effective_user or not admin_mi(update.effective_user.id):
        return
    try:
        hedef = int(context.args[0])
    except Exception:
        return await update.message.reply_text(f"Kullanım: /{'ban' if ban else 'unban'} <kullanıcı_id>")
    if ban:
        BANLI.add(hedef)
    else:
        BANLI.discard(hedef)
    kirli()
    await update.message.reply_text(f"{'🚫 Banlandı' if ban else '✅ Ban kaldırıldı'}: {hedef}")


async def apitest(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not admin_mi(update.effective_user.id):
        return
    await update.message.reply_text("🔎 API'ler kontrol ediliyor")
    satir = []
    for api in APIS:
        try:
            data = await asyncio.wait_for(asyncio.to_thread(api_cek, api["url"]), timeout=20)
            items = satirlari_al(data)
            if items is None:
                satir.append(f"❌ <b>{api['name']}:</b> beklenmeyen format")
                continue
            say = {}
            for it in items:
                u = ulke_bul(it[0])[2]
                say[u] = say.get(u, 0) + 1
            ozet = ", ".join(f"{u} {c}" for u, c in sorted(say.items(), key=lambda x: -x[1])[:8]) or "boş"
            satir.append(f"✅ <b>{api['name']}:</b> {len(items)} kayıt\n      {html.escape(ozet)}")
        except Exception as e:
            satir.append(f"❌ <b>{api['name']}:</b> {html.escape(type(e).__name__ + ': ' + str(e)[:80])}")
    await update.message.reply_text("📡 <b>API testi</b>\n\n" + "\n".join(satir), parse_mode="HTML")


def adm_kb():
    dur = "🟢 Bakım Modu: AÇIK" if DURUM["duraklat"] else "🛠 Bakım Modu: Kapalı"
    return kb(
        [btn("İstatistik", cb="adm_stat", emoji="📊", stil="primary"), btn("API Durumu", cb="adm_api", emoji="📡", stil="primary")],
        [btn("Stok Özeti", cb="adm_stok", emoji="📦", stil="primary"), btn("Duyuru Yap", cb="adm_duyuru", emoji="📢", stil="success")],
        [btn("Ülke → Kategori", cb="adm_harita", emoji="🗺", stil="primary"), btn("Stok Dağıtım", cb="adm_dagitim", emoji="⏱", stil="primary")],
        [btn("Kullanıcı & Ban", cb="adm_user", emoji="👥", stil="primary"), btn("Zorunlu Kanallar", cb="adm_kanal", emoji="📢", stil="primary")],
        [btn("Adminler", cb="adm_adm", emoji="👑", stil="primary"), btn("Kullanıcı Bilgisi", cb="adm_bilgi", emoji="🔎", stil="primary")],
        [btn("Bekleyenleri Sıfırla", cb="adm_sifirla", emoji="♻️", stil="danger"), btn("DB Yedeği", cb="adm_yedek", emoji="📤", stil="success")],
        [btn("Kullanıcıya Mesaj", cb="adm_dm", emoji="✉️", stil="primary"), btn("Kullanıcı Dökümü", cb="adm_dokum", emoji="📄", stil="primary")],
        [btn("Manuel Stok Ekle", cb="adm_mstok", emoji="➕", stil="success"), btn("Platform Stok Sil", cb="adm_pstok", emoji="🗑", stil="danger")],
        [btn("Kod Bildirimi " + ("Kapalı" if STAT.get("bildirim_kapali") else "Açık"), cb="adm_bild", emoji="🔔", stil="primary"),
         btn("Grup Testi", cb="adm_gtest", emoji="📡", stil="primary")],
        [btn("Sistem Özeti", cb="adm_sis", emoji="🖥", stil="primary"),
         btn("Referans " + ("Kapalı" if STAT.get("ref_kapali") else "Açık"), cb="adm_ref", emoji="👥", stil="primary")],
        [btn(dur.split(" ", 1)[1], cb="adm_pause", emoji=dur.split(" ", 1)[0], stil="danger"),
         btn("Bakım Mesajı", cb="adm_bmsj", emoji="📝", stil="primary")],
        [btn("Stok Temizle", cb="adm_stoksil", emoji="🧹", stil="danger")],
        [btn("Yedek Yükle (json / zip)", cb="adm_yukle", emoji="📥", stil="success")],
        [btn("Ana Menü", cb="menu", emoji="🏠")])


def adm_stat_metin():
    bugun = time.time() - 86400
    yeni = sum(1 for k in KULLANICI.values() if k.get("kayit", 0) >= bugun)
    return (f"<b>📊 İstatistik</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"👥 Kullanıcı: <code>{len(KULLANICI)}</code> (24 saatte +{yeni})\n"
            f"🚫 Banlı: <code>{len(BANLI)}</code>\n"
            f"📲 Verilen numara: <code>{STAT.get('toplam_numara', 0)}</code>\n"
            f"🔑 Teslim edilen kod: <code>{STAT.get('toplam_kod', 0)}</code>\n"
            f"⏳ Bekleyen numara: <code>{sum(1 for a in ATAMA.values() if a.get('aktif'))}</code>\n"
            f"📦 Aktif stok: <code>{sum(platform_ozet().values())}</code>\n"
            f"⚡ Son 30 dk kod: <code>{son_kod_sayisi()}</code>")


def adm_api_metin():
    satir = []
    for n, d in APIDURUM.items():
        ikon = "✅" if d["ok"] else "⏳" if d["ok"] is None else "❌"
        sn = f" · {int(time.time() - d['zaman'])} sn önce" if d["zaman"] else ""
        satir.append(f"{ikon} <b>{n}:</b> {html.escape(d['ozet'])}{sn}")
    return "<b>📡 API Durumu</b>\n━━━━━━━━━━━━━━━━━━\n" + ("\n".join(satir) or "Henüz veri yok")


def hedef_bul(t):
    t = (t or "").strip()
    if re.fullmatch(r"\d{5,15}", t):
        return int(t)
    un = t.lstrip("@").lower()
    if un:
        for k, v in KULLANICI.items():
            if (v.get("un") or "").lower() == un:
                return int(k)
    return None


def ad_str(uid):
    k = KULLANICI.get(str(uid), {})
    un = f" (@{k['un']})" if k.get("un") else ""
    return html.escape((k.get("ad") or "—")[:24]) + un


def kullanici_metin(hid):
    k = KULLANICI.get(str(hid))
    if not k:
        return f"❌ <code>{hid}</code> kayıtlı değil (botu hiç açmamış)"
    f = lambda t: datetime.fromtimestamp(t, TR_TZ).strftime("%d.%m.%Y %H:%M") if t else "—"
    akt = AKTIF.get(hid)
    return (f"<b>🔎 Kullanıcı</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"👤 {ad_str(hid)}\n🆔 <code>{hid}</code>\n"
            f"📅 Kayıt: {f(k.get('kayit'))}\n🕒 Son görülme: {f(k.get('son'))}\n"
            f"📲 Aldığı numara: <code>{k.get('numara', 0)}</code>\n🔑 Aldığı kod: <code>{k.get('kod', 0)}</code>\n"
            f"🚫 Ban: {'evet' if hid in BANLI else 'hayır'}   👑 Admin: {'evet' if hid in ADMINS else 'hayır'}\n"
            f"⏳ Aktif numara: {('<code>+' + akt + '</code>') if akt else '—'}")


def adm_user_kb():
    return kb([btn("Banla", cb="adm_ban", emoji="🚫", stil="danger"), btn("Ban Kaldır", cb="adm_unban", emoji="🟢", stil="success")],
              [btn("Banlı Listesi", cb="adm_banli", emoji="📋", stil="primary"), btn("Son Kullanıcılar", cb="adm_son", emoji="👥", stil="primary")],
              [btn("Panele Dön", cb="adm", emoji="⬅️")])


def kanal_menu():
    t = ("<b>📢 Zorunlu Kanallar</b>\n━━━━━━━━━━━━━━━━━━\n" +
         ("\n".join(f"• {html.escape(str(k['ad']))} — {html.escape(k['link'])}" for k in KANALLAR) if KANALLAR
          else "Liste boş kullanıcılar direkt ana menüyü görür") +
         "\n\n💡 Bot eklediğin kanalda <b>admin</b> olmalı")
    satir = [[btn("Kanal Ekle", cb="adm_kekle", emoji="➕", stil="success"),
              btn("Elle Ekle", cb="adm_kelle", emoji="⌨️", stil="primary")]]
    for i, k in enumerate(KANALLAR):
        satir.append([btn(f"{str(k['ad'])[:18]}", cb=f"adm_kduz:{i}", emoji="✏️", stil="primary"),
                      btn("Kaldır", cb=f"adm_ksil:{i}", emoji="🗑", stil="danger")])
    satir.append([btn("Panele Dön", cb="adm", emoji="⬅️")])
    return t, kb(*satir)


def admin_menu():
    t = "<b>👑 Adminler</b>\n━━━━━━━━━━━━━━━━━━\n" + "\n".join(
        f"{'👑' if a == OWNER_ID else '🔧'} <code>{a}</code> {ad_str(a)}" for a in ADMINS)
    satir = [[btn("Admin Ekle", cb="adm_aekle", emoji="➕", stil="success")]]
    for a in ADMINS:
        if a != OWNER_ID:
            satir.append([btn(f"{a} adminliği al", cb=f"adm_asil:{a}", emoji="🗑", stil="danger")])
    satir.append([btn("Panele Dön", cb="adm", emoji="⬅️")])
    return t + "\n\n<i>Admin ekleme/çıkarma sadece kurucuda</i>", kb(*satir)


def banli_menu():
    t = "<b>📋 Banlı Listesi</b>\n━━━━━━━━━━━━━━━━━━\n" + (
        "\n".join(f"• <code>{b}</code> {ad_str(b)}" for b in sorted(BANLI)[:30]) if BANLI else "Banlı kimse yok")
    dug = [btn(f"{b} kaldır", cb=f"adm_ub:{b}", emoji="🟢") for b in sorted(BANLI)[:20]]
    satir = [dug[i:i + 2] for i in range(0, len(dug), 2)]
    satir.append([btn("Geri", cb="adm_user", emoji="⬅️")])
    return t, kb(*satir)


async def admin_callback_ek(q, context, uid, data):
    bot = q.get_bot()
    geri = kb([btn("Panele Dön", cb="adm", emoji="⬅️")])
    sor = {"adm_ban": ("ban", "🚫 <b>Banla</b>\n\nKullanıcının ID'sini ya da @kullanıcıadını yaz"),
           "adm_unban": ("unban", "🟢 <b>Ban Kaldır</b>\n\nKullanıcının ID'sini ya da @kullanıcıadını yaz"),
           "adm_bilgi": ("kul_bilgi", "🔎 <b>Kullanıcı Bilgisi</b>\n\nKullanıcının ID'sini ya da @kullanıcıadını yaz"),
           "adm_aekle": ("admin_ekle", "👑 <b>Admin Ekle</b>\n\nYeni adminin ID'sini ya da @kullanıcıadını yaz"),
           "adm_dm": ("dm_hedef", "✉️ <b>Kullanıcıya Mesaj</b>\n\nMesaj atacağın kullanıcının ID'sini ya da @kullanıcıadını yaz"),
           "adm_mstok": ("mstok", "➕ <b>Manuel Stok Ekle</b>\n\nİlk satıra platformu, altına numaraları yaz\n\n<code>whatsapp\n905321234567\n905331234567</code>\n\n"
                                  "Numaralar ülke koduyla yazılmalı, + olsa da olur"),
           "adm_bmsj": ("bakim_mesaj", "📝 <b>Bakım Mesajı</b>\n\nBakım modunda kullanıcılara gösterilecek mesajı yaz\nVarsayılana dönmek için <code>sifirla</code> yaz"),
           "adm_kelle": ("kanal_elle", "⌨️ <b>Zorunlu Kanalı Elle Ekle</b>\n\nŞu biçimde yaz:\n<code>ID | LINK | AD</code>\n\n"
                                       "Örnek:\n<code>-1001234567890 | https://t.me/+AbCdEf | Ana Kanal</code>\n\n"
                                       "Herkese açık kanalda ID yerine <code>@kanaladi</code> yazabilirsin, AD boş bırakılabilir\n"
                                       "Bot o kanalda <b>admin</b> olmalı"),
           "adm_kekle": ("kanal_ekle", "📢 <b>Zorunlu Kanal Ekle</b>\n\nEklemek istediğin kanaldan <b>herhangi bir mesajı buraya ilet</b> (forward)\n"
                                  "Bot o kanalda <b>admin</b> olmalı. Kanal özelse botta <b>Kullanıcıları bağlantı ile davet et</b> yetkisi de açık olmalı")}
    if data == "adm_yukle":
        if uid != OWNER_ID:
            await uyari(q, "⚠️ Yedek yükleme sadece kurucuda")
            return True
        context.user_data["adm_step"] = "yedek_yukle"
        await duzenle(q, "📥 <b>Yedek Yükle</b>\n\nYedek dosyasını (<code>state.json</code> ya da içinde json olan <code>.zip</code>) şimdi gönder.\n\n"
                         "Yedekteki stok, kullanıcı, API anahtarı, ban, kanal ve admin kayıtları şu anki verinin üstüne eklenir; "
                         "aynı kayıt varsa yedektekisi geçerli olur. Yüklemeden önce mevcut kayıt <code>.bak</code> olarak saklanır.\n\nVazgeçmek için /iptal", geri)
        return True
    if data in sor:
        if data == "adm_aekle" and uid != OWNER_ID:
            await uyari(q, "⚠️ Admin ekleme sadece kurucuda")
            return True
        context.user_data["adm_step"], metin = sor[data]
        await duzenle(q, metin + "\nVazgeçmek için /iptal", geri)
        return True
    if data == "adm_user":
        await duzenle(q, f"<b>👥 Kullanıcı & Ban</b>\n━━━━━━━━━━━━━━━━━━\n👥 Toplam: <code>{len(KULLANICI)}</code>\n"
                         f"🚫 Banlı: <code>{len(BANLI)}</code>", adm_user_kb())
        return True
    if data == "adm_banli":
        t, k = banli_menu()
        await duzenle(q, t, k)
        return True
    if data.startswith("adm_ub:"):
        BANLI.discard(int(data[7:]))
        kirli()
        t, k = banli_menu()
        await duzenle(q, t, k)
        return True
    if data == "adm_son":
        sirali = sorted(KULLANICI.items(), key=lambda x: -x[1].get("son", 0))[:15]
        satir = [f"<code>{u}</code> {ad_str(u)} · 🔑 {d.get('kod', 0)}" for u, d in sirali]
        await duzenle(q, "<b>👥 Son Kullanıcılar</b>\n━━━━━━━━━━━━━━━━━━\n" + ("\n".join(satir) or "Kimse yok"),
                      kb([btn("Geri", cb="adm_user", emoji="⬅️")]))
        return True
    if data == "adm_kanal":
        t, k = kanal_menu()
        await duzenle(q, t, k)
        return True
    if data.startswith("adm_kduz:"):
        i = int(data[9:])
        if not (0 <= i < len(KANALLAR)):
            t, k = kanal_menu()
            await duzenle(q, t, k)
            return True
        kk = KANALLAR[i]
        await duzenle(q, "<b>✏️ Kanal Düzenle</b>\n━━━━━━━━━━━━━━━━━━\n"
                         f"📛 Ad: {html.escape(str(kk['ad']))}\n🆔 ID: <code>{html.escape(str(kk['id']))}</code>\n"
                         f"🔗 Link: {html.escape(str(kk['link']))}",
                      kb([btn("Adı Değiştir", cb=f"adm_kd:{i}:ad", emoji="📛"), btn("Linki Değiştir", cb=f"adm_kd:{i}:link", emoji="🔗")],
                         [btn("ID Değiştir", cb=f"adm_kd:{i}:id", emoji="🆔")],
                         [btn("Kanallara Dön", cb="adm_kanal", emoji="⬅️")]))
        return True
    if data.startswith("adm_kd:"):
        try:
            _, i, alan = data.split(":")
            i = int(i)
        except ValueError:
            return True
        if 0 <= i < len(KANALLAR) and alan in ("ad", "link", "id"):
            context.user_data["adm_step"] = "kanal_duz"
            context.user_data["kanal_duz"] = (i, alan)
            soru = {"ad": "📛 Yeni <b>adı</b> yaz",
                    "link": "🔗 Yeni <b>linki</b> yaz (https://t.me/...)",
                    "id": "🆔 Yeni <b>ID</b>'yi yaz (-100... ya da @kanaladi)"}[alan]
            await duzenle(q, soru + "\nVazgeçmek için /iptal", geri)
        return True
    if data.startswith("adm_ksil:"):
        i = int(data[9:])
        if 0 <= i < len(KANALLAR):
            KANALLAR.pop(i)
            KANAL_OK.clear()
            kirli()
        t, k = kanal_menu()
        await duzenle(q, t, k)
        return True
    if data == "adm_adm":
        t, k = admin_menu()
        await duzenle(q, t, k)
        return True
    if data.startswith("adm_asil:"):
        if uid != OWNER_ID:
            await uyari(q, "⚠️ Admin çıkarma sadece kurucuda")
            return True
        hid = int(data[9:])
        if hid != OWNER_ID and hid in ADMINS:
            ADMINS.remove(hid)
            kirli()
        t, k = admin_menu()
        await duzenle(q, t, k)
        return True
    if data == "adm_sifirla":
        n = sum(1 for a in ATAMA.values() if a.get("aktif"))
        await duzenle(q, f"♻️ <b>Bekleyen numaralar sıfırlanacak</b>\n\n<code>{n}</code> aktif numara iptal olur ve stoğa geri döner emin misin",
                      kb([btn("Evet, sıfırla", cb="adm_sifirla_ok", emoji="✅", stil="danger"), btn("Vazgeç", cb="adm", emoji="↩️")]))
        return True
    if data == "adm_sifirla_ok":
        n = 0
        for num, a in list(ATAMA.items()):
            if a.get("aktif"):
                a["aktif"] = False
                KULLANILAN.pop(num, None)
                n += 1
                if a.get("mid"):
                    await mesaj_duzenle(bot, a["chat"], a["mid"], numara_metni(num, a, "iptal"), numara_kb(num, a, "iptal"))
                    await asyncio.sleep(0.05)
        AKTIF.clear()
        kirli()
        await duzenle(q, f"✅ <code>{n}</code> numara sıfırlandı ve stoğa döndü", geri)
        return True
    if data == "adm_dokum":
        import io
        f = lambda t: datetime.fromtimestamp(t, TR_TZ).strftime("%d.%m.%Y %H:%M") if t else "-"
        satir = ["id | ad | kullanıcı adı | kayıt | son görülme | numara | kod | ban"]
        for u, d in sorted(KULLANICI.items(), key=lambda x: -x[1].get("kayit", 0)):
            satir.append(f"{u} | {d.get('ad', '')} | @{d.get('un', '')} | {f(d.get('kayit'))} | {f(d.get('son'))} | "
                         f"{d.get('numara', 0)} | {d.get('kod', 0)} | {'BAN' if int(u) in BANLI else ''}")
        veri = io.BytesIO("\n".join(satir).encode("utf-8"))
        veri.name = "kullanicilar.txt"
        await bot.send_document(q.message.chat_id, veri, filename="kullanicilar.txt",
                                caption=f"📄 {len(KULLANICI)} kullanıcı · {simdi_str('%d.%m.%Y %H:%M')}")
        return True
    if data == "adm_ref":
        STAT["ref_kapali"] = not STAT.get("ref_kapali", False)
        kirli()
        await duzenle(q, f"👥 Referans sistemi: {'❌ <b>kapalı</b> kimseden davet istenmez' if STAT['ref_kapali'] else '✅ <b>açık</b> adminler hariç herkes ' + str(REF_SAYI) + ' kişi davet etmeli'}\n"
                         "<i>Adminler her zaman muaf</i>", adm_kb())
        return True
    if data == "adm_bild":
        STAT["bildirim_kapali"] = not STAT.get("bildirim_kapali", False)
        kirli()
        await duzenle(q, f"🔔 Kod teslim bildirimi: {'❌ <b>kapalı</b>' if STAT['bildirim_kapali'] else '✅ <b>açık</b>'}\n"
                         "<i>Açıkken her teslim edilen kod için adminlere bilgi gelir</i>", adm_kb())
        return True
    if data == "adm_gtest":
        if not OTP_GRUP_ID:
            await uyari(q, "⚠️ Grup yayını kapalı (OTP_GRUP_ID 0)")
            return True
        try:
            m = await bot.get_chat_member(OTP_GRUP_ID, bot.id)
            await bot.send_message(OTP_GRUP_ID, f"✅ Test mesajı · {simdi_str()}")
            sonuc = f"✅ Grup çalışıyor\nBotun durumu: <code>{m.status}</code>"
        except Exception as e:
            sonuc = f"❌ Gruba yazılamadı\n<code>{html.escape(str(e)[:150])}</code>\nBot grupta <b>admin</b> olmalı"
        await duzenle(q, f"<b>📡 Grup Testi</b>\n━━━━━━━━━━━━━━━━━━\n{sonuc}", geri)
        return True
    if data == "adm_sis":
        sn = int(time.time() - BASLANGIC)
        try:
            boyut = os.path.getsize(STATE_FILE) // 1024
        except Exception:
            boyut = 0
        api_ok = sum(1 for d in APIDURUM.values() if d["ok"])
        await duzenle(q, f"<b>🖥 Sistem Özeti</b>\n━━━━━━━━━━━━━━━━━━\n"
                         f"⏱ Çalışma süresi: <code>{sn // 86400}g {sn % 86400 // 3600}s {sn % 3600 // 60}dk</code>\n"
                         f"📡 API: <code>{api_ok}/{len(APIDURUM)}</code> çalışıyor\n"
                         f"📦 Aktif stok: <code>{sum(platform_ozet().values())}</code>\n"
                         f"⏳ Bekleyen numara: <code>{sum(1 for a in ATAMA.values() if a.get('aktif'))}</code>\n"
                         f"👥 Kullanıcı: <code>{len(KULLANICI)}</code>   🚫 Banlı: <code>{len(BANLI)}</code>\n"
                         f"📢 Zorunlu kanal: <code>{len(KANALLAR)}</code>\n"
                         f"💾 Kayıt dosyası: <code>{boyut} KB</code>\n"
                         f"🔧 Bot: {'⏸ duraklatıldı' if DURUM['duraklat'] else '▶️ çalışıyor'}",
                      kb([btn("Yenile", cb="adm_sis", emoji="🔄")], [btn("Panele Dön", cb="adm", emoji="⬅️")]))
        return True
    if data == "adm_pstok":
        ozet = platform_ozet()
        satir = [[btn(f"{plat_ad(p)} ({sayi})", cb=f"adm_ps:{p}", emoji=plat_emoji(p), stil="danger")] for p, sayi in ozet.items()]
        satir.append([btn("Panele Dön", cb="adm", emoji="⬅️")])
        await duzenle(q, "<b>🗑 Platform Stok Sil</b>\n\nStoğunu silmek istediğin platformu seç" if ozet else "Stok boş", kb(*satir))
        return True
    if data.startswith("adm_ps:"):
        p = data[7:]
        await duzenle(q, f"🗑 <b>{html.escape(plat_ad(p))}</b> platformunun tüm stoğu silinecek emin misin",
                      kb([btn("Evet, sil", cb=f"adm_psok:{p}", emoji="✅", stil="danger"), btn("Vazgeç", cb="adm_pstok", emoji="↩️")]))
        return True
    if data.startswith("adm_psok:"):
        p = data[9:]
        for key in [k for k in STOK if k.split("|")[0] == p]:
            del STOK[key]
        kirli()
        await duzenle(q, f"✅ {html.escape(plat_ad(p))} stoğu temizlendi", kb([btn("Platformlar", cb="adm_pstok", emoji="🗑")], [btn("Panele Dön", cb="adm", emoji="⬅️")]))
        return True
    if data == "adm_yedek":
        try:
            durum_kaydet()
            with open(STATE_FILE, "rb") as f:
                await bot.send_document(q.message.chat_id, f, filename="state.json",
                                        caption=f"📤 Yedek · {simdi_str('%d.%m.%Y %H:%M')}")
        except Exception as e:
            await uyari(q, f"❌ Yedek gönderilemedi: {str(e)[:100]}")
        return True
    return False


async def admin_adim(update, context, adim):
    msg, uid = update.message, update.effective_user.id
    t = (msg.text or "").strip()
    geri = kb([btn("Panele Dön", cb="adm", emoji="⬅️")])

    async def cevap(metin, k=geri):
        await gonder(context.bot, msg.chat_id, metin, k)

    if adim == "kanal_duz":
        i, alan = context.user_data.pop("kanal_duz", (None, None))
        kanallar_kb = kb([btn("Kanallar", cb="adm_kanal", emoji="📢")], [btn("Panele Dön", cb="adm", emoji="⬅️")])
        if i is None or not (0 <= i < len(KANALLAR)):
            return await cevap("⚠️ Kanal bulunamadı", kanallar_kb)
        kk = KANALLAR[i]

        async def tekrar(neden):
            context.user_data["adm_step"] = adim
            context.user_data["kanal_duz"] = (i, alan)
            return await cevap(neden + "\nVazgeçmek için /iptal")

        if alan == "ad":
            if not t:
                return await tekrar("⚠️ Ad boş olamaz, tekrar yaz")
            kk["ad"] = t[:40]
        elif alan == "link":
            if not re.match(r"https?://", t):
                return await tekrar("⚠️ Link <b>https://</b> ile başlamalı, tekrar yaz")
            kk["link"] = t
            mm = re.match(r"https?://t\.me/([A-Za-z][A-Za-z0-9_]{3,})/?$", t)
            kk["un"] = mm.group(1) if mm else ""
        else:
            yeni = int(t) if re.fullmatch(r"-?\d+", t) else kanal_norm(t)
            if yeni is None:
                return await tekrar("⚠️ Geçersiz ID. <code>-1001234567890</code> ya da <code>@kanaladi</code> yaz")
            kk["id"] = yeni
        KANAL_OK.clear()
        kirli()
        return await cevap(f"✅ Güncellendi\n📛 {html.escape(str(kk['ad']))}\n🆔 <code>{html.escape(str(kk['id']))}</code>\n"
                           f"🔗 {html.escape(str(kk['link']))}", kanallar_kb)

    if adim == "kanal_elle":
        kanallar_kb = kb([btn("Kanallar", cb="adm_kanal", emoji="📢")], [btn("Panele Dön", cb="adm", emoji="⬅️")])

        async def tekrar(neden):
            context.user_data["adm_step"] = adim
            return await cevap(neden + "\nBiçim: <code>ID | LINK | AD</code>\nVazgeçmek için /iptal")

        parca = [x.strip() for x in t.split("|")]
        if len(parca) < 2:
            return await tekrar("⚠️ En az ID ve link yazmalısın")
        kid = int(parca[0]) if re.fullmatch(r"-?\d+", parca[0]) else kanal_norm(parca[0])
        link = parca[1]
        if kid is None:
            return await tekrar("⚠️ ID geçersiz")
        if not re.match(r"https?://", link):
            return await tekrar("⚠️ Link <b>https://</b> ile başlamalı")
        if any(str(k["id"]) == str(kid) for k in KANALLAR):
            return await cevap("ℹ️ Bu kanal zaten listede", kanallar_kb)
        try:
            m = await context.bot.get_chat_member(kid, context.bot.id)
            if m.status not in ("administrator", "creator"):
                raise RuntimeError("admin değil")
        except Exception:
            return await tekrar("❌ Bot bu kanalda <b>admin değil</b> ya da ID yanlış. Botu kanala admin yapıp tekrar yaz")
        ad = parca[2][:40] if len(parca) > 2 and parca[2] else ""
        if not ad:
            try:
                ad = ((await context.bot.get_chat(kid)).title or str(kid))[:40]
            except Exception:
                ad = str(kid)
        mm = re.match(r"https?://t\.me/([A-Za-z][A-Za-z0-9_]{3,})/?$", link)
        KANALLAR.append({"id": kid, "ad": ad, "link": link, "un": mm.group(1) if mm else ""})
        KANAL_OK.clear()
        kirli()
        return await cevap(f"✅ {html.escape(ad)} zorunlu kanal olarak eklendi\n🆔 <code>{html.escape(str(kid))}</code>\n🔗 {html.escape(link)}", kanallar_kb)

    if adim == "kanal_ekle":
        fo = getattr(msg, "forward_origin", None)
        chat = (getattr(fo, "chat", None) or getattr(fo, "sender_chat", None)) if fo is not None else None
        if chat is None:
            context.user_data["adm_step"] = adim
            return await cevap("⚠️ Kanaldan bir mesaj <b>ilet</b> (forward) link ya da @ yazmana gerek yok\n"
                               "Kanalın mesajı gizli kullanıcı olarak iletilmişse ya da kanal iletmeye kapalıysa başka bir mesaj dene\n"
                               "Vazgeçmek için /iptal")
        cid = chat.id
        if any(str(k["id"]) == str(cid) for k in KANALLAR):
            return await cevap(f"ℹ️ {html.escape(chat.title or str(cid))} zaten listede")
        try:
            m = await context.bot.get_chat_member(cid, context.bot.id)
            if m.status not in ("administrator", "creator"):
                raise RuntimeError("admin değil")
        except Exception:
            context.user_data["adm_step"] = adim
            return await cevap(f"❌ {html.escape(chat.title or str(cid))} eklenemedi\n"
                               "Bot o kanalda <b>admin değil</b> botu kanala admin yap, sonra kanaldan tekrar bir mesaj ilet\n"
                               "Vazgeçmek için /iptal")
        try:
            ch = await context.bot.get_chat(cid)
        except Exception:
            ch = chat
        un = (getattr(ch, "username", None) or "").strip()
        ad = (getattr(ch, "title", None) or un or str(cid))[:40]
        if un:
            link = f"https://t.me/{un}"
            tur = "herkese açık"
        else:
            link = None
            try:
                lk = await context.bot.create_chat_invite_link(cid, name="Zorunlu kanal")
                link = lk.invite_link
            except Exception as e:
                log.warning(f"Davet bağlantısı oluşturulamadı ({cid}): {e}")
            if not link:
                context.user_data["adm_step"] = adim
                return await cevap(f"❌ {html.escape(ad)} özel bir kanal ve bot bağlantı oluşturamadı\n"
                                   "Botun yöneticilik yetkilerinden <b>Kullanıcıları bağlantı ile davet et</b> iznini aç, "
                                   "sonra kanaldan tekrar bir mesaj ilet\nVazgeçmek için /iptal")
            tur = "özel (bağlantı botla oluşturuldu)"
        KANALLAR.append({"id": cid, "ad": ad, "link": link, "un": un})
        KANAL_OK.clear()
        kirli()
        return await cevap(f"✅ {html.escape(ad)} zorunlu kanal olarak eklendi\n🔗 {html.escape(link)}\n🔒 Tür: {tur}",
                           kb([btn("Kanallar", cb="adm_kanal", emoji="📢")], [btn("Panele Dön", cb="adm", emoji="⬅️")]))

    if adim == "bakim_mesaj":
        if t.lower() == "sifirla":
            STAT.pop("bakim_mesaj", None)
        else:
            STAT["bakim_mesaj"] = t[:180]
        kirli()
        return await cevap(f"✅ Bakım mesajı:\n{html.escape(bakim_metin())}")
    if adim == "mstok":
        satirlar = [x.strip() for x in t.splitlines() if x.strip()]
        ad = (satirlar[0].lower() if satirlar else "")
        plat = next((slug for slug, v in PLATFORMLAR.items() if ad in (slug, v[0].lower())), None)
        if not plat:
            context.user_data["adm_step"] = adim
            return await cevap("⚠️ İlk satırda platform adı olmalı örnek: <code>whatsapp</code>\nPlatformlar: "
                               + ", ".join(f"<code>{s}</code>" for s in PLATFORMLAR) + "\nVazgeçmek için /iptal")
        sayilar = {re.sub(r"\D", "", x) for x in re.findall(r"\+?\d[\d ]{6,18}\d", "\n".join(satirlar[1:]))}
        ekle = [n for n in sayilar if 7 <= len(n) <= 15]
        if not ekle:
            context.user_data["adm_step"] = adim
            return await cevap("⚠️ Numara bulunamadı platformun altına numaraları yaz\nVazgeçmek için /iptal")
        for n in ekle:
            stok_ekle(plat, n, manuel=True)
        return await cevap(f"✅ <b>{html.escape(plat_ad(plat))}</b> stoğuna <code>{len(ekle)}</code> numara eklendi\n"
                           f"<i>Stok ömrü {STOK_OMUR // 86400} gün sonra düşer</i>")
    if adim == "dm_metin":
        hid = context.user_data.pop("dm_hedef", None)
        if hid is None:
            return await cevap("⚠️ Hedef kayboldu baştan başla")
        try:
            await context.bot.copy_message(hid, msg.chat_id, msg.message_id)
            return await cevap(f"✅ Mesaj gitti: <code>{hid}</code> {ad_str(hid)}")
        except Exception as e:
            return await cevap(f"❌ Gitmedi: <code>{html.escape(str(e)[:120])}</code>")

    hedef = hedef_bul(t)
    if hedef is None:
        context.user_data["adm_step"] = adim
        return await cevap("⚠️ Geçerli bir ID ya da @kullanıcıadı yaz (kullanıcı botu en az 1 kez açmış olmalı)\nVazgeçmek için /iptal")
    if adim == "dm_hedef":
        context.user_data["dm_hedef"] = hedef
        context.user_data["adm_step"] = "dm_metin"
        return await cevap(f"✉️ <code>{hedef}</code> {ad_str(hedef)}\n\nŞimdi göndereceğin mesajı yaz metin fotoğraf video olur\nVazgeçmek için /iptal")
    if adim == "ban":
        if hedef in ADMINS:
            return await cevap("⚠️ Adminler banlanamaz")
        BANLI.add(hedef)
        kirli()
        return await cevap(f"🚫 Banlandı: <code>{hedef}</code> {ad_str(hedef)}", adm_user_kb())
    if adim == "unban":
        BANLI.discard(hedef)
        kirli()
        return await cevap(f"🟢 Ban kaldırıldı: <code>{hedef}</code> {ad_str(hedef)}", adm_user_kb())
    if adim == "kul_bilgi":
        return await cevap(kullanici_metin(hedef))
    if adim == "admin_ekle":
        if uid != OWNER_ID:
            return await cevap("⚠️ Admin ekleme sadece kurucuda")
        if hedef not in ADMINS:
            ADMINS.append(hedef)
            BANLI.discard(hedef)
            kirli()
        t2, k2 = admin_menu()
        return await cevap("✅ Admin eklendi\n\n" + t2, k2)


async def admin_callback(q, context, uid, data):
    if data == "adm":
        return await duzenle(q, "<b>🔧 Yönetim Paneli</b>", adm_kb())
    geri = kb([btn("Panele Dön", cb="adm", emoji="⬅️")])
    if await admin_callback_ek(q, context, uid, data):
        return
    if data == "adm_stat":
        return await duzenle(q, adm_stat_metin(), geri)
    if data == "adm_api":
        return await duzenle(q, adm_api_metin(), kb([btn("Yenile", cb="adm_api", emoji="🔄")], [btn("Panele Dön", cb="adm", emoji="⬅️")]))
    if data == "adm_stok":
        satir = []
        for p, s in platform_ozet().items():
            ulkeler = ", ".join(f"{ULKE.get(d, ('', '?'))[1]} {c}" for d, c in ulke_ozet(p)[:5])
            satir.append(f"{plat_emoji(p)} <b>{html.escape(plat_ad(p))}</b> <code>{s}</code>\n   {html.escape(ulkeler)}")
        return await duzenle(q, "<b>📦 Stok Özeti</b>\n━━━━━━━━━━━━━━━━━━\n" + ("\n".join(satir) or "Stok boş"), geri)
    if data == "adm_harita":
        return await duzenle(q, harita_metni(), kb([btn("Yenile", cb="adm_harita", emoji="🔄")], [btn("Panele Dön", cb="adm", emoji="⬅️")]))
    if data in ("adm_dagitim", "adm_dolum_now"):
        ek = ""
        if data == "adm_dolum_now":
            ek = (f"✅ <code>{stok_dagit(sayi=random.randint(STOK_TG_MIN, STOK_TG_MAX), plat=TG_PLAT) + stok_dagit(sayi=STOK_DOLUM_SAYI, plat=TG_PLAT, haric=True)}</code> "
                  f"numara stoğa yüklendi (eski stok silindi)\n\n")
        return await duzenle(q, ek + dagitim_metni(),
                             kb([btn("Şimdi 50 Yükle", cb="adm_dolum_now", emoji="⚡", stil="success")],
                                [btn("Yenile", cb="adm_dagitim", emoji="🔄")],
                                [btn("Panele Dön", cb="adm", emoji="⬅️")]))
    if data == "adm_pause":
        DURUM["duraklat"] = not DURUM["duraklat"]
        STAT["bakim"] = DURUM["duraklat"]
        kirli()
        return await duzenle(q, f"<b>🔧 Yönetim Paneli</b>\nBakım modu: {'🛠 <b>AÇIK</b> kullanıcılar botu kullanamaz sadece adminler girer' if DURUM['duraklat'] else '✅ <b>kapalı</b> bot herkese açık'}", adm_kb())
    if data == "adm_stoksil":
        return await duzenle(q, "🧹 <b>Tüm stok silinecek</b> emin misin",
                             kb([btn("Evet, sil", cb="adm_stoksil_ok", emoji="✅", stil="danger"), btn("Vazgeç", cb="adm", emoji="↩️")]))
    if data == "adm_stoksil_ok":
        STOK.clear()
        kirli()
        return await duzenle(q, "✅ Stok temizlendi yeni SMS geldikçe tekrar dolar", geri)
    if data == "adm_duyuru":
        context.user_data["adm_step"] = "duyuru"
        return await duzenle(q, "📢 <b>Duyuru</b>\n\nGöndereceğin mesajı yaz metin fotoğraf video olur\nVazgeçmek için /iptal", geri)


async def duyuru_gonder(context, admin_id, kaynak_chat, kaynak_mid):
    ok = fail = 0
    for uid in list(KULLANICI):
        if int(uid) in BANLI:
            continue
        try:
            await context.bot.copy_message(int(uid), kaynak_chat, kaynak_mid)
            ok += 1
        except RetryAfter as e:
            ra = e.retry_after
            await asyncio.sleep((ra.total_seconds() if hasattr(ra, "total_seconds") else float(ra)) + 1)
        except Exception:
            fail += 1
        await asyncio.sleep(0.06)
    await gonder(context.bot, admin_id, f"📢 <b>Duyuru bitti</b>\n✅ Giden: <code>{ok}</code>\n❌ Gitmeyen: <code>{fail}</code>")


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = q.from_user.id
    data = q.data or ""
    if uid in BANLI:
        return await q.answer()
    kullanici_kaydet(q.from_user)
    if DURUM["duraklat"] and not admin_mi(uid):
        return await q.answer(bakim_metin()[:190], show_alert=True)

    if data == "kanal_ok":
        KANAL_OK.pop(uid, None)
        if await kanal_eksik(q.get_bot(), uid):
            return await q.answer("❌ Hâlâ katılmadığın kanal var", show_alert=True)
        await q.answer("✅ Tamamdır")
        await ref_say(q.get_bot(), uid)
        if ref_gerekli(uid):
            t, k = ref_ekran(q.get_bot(), uid)
            return await duzenle(q, t, k)
        return await duzenle(q, ana_metin(), ana_kb(uid))
    eksik = await kanal_eksik(q.get_bot(), uid)
    if eksik:
        await q.answer("📢 Önce kanallara katılmalısın", show_alert=True)
        return await kanal_iste(q.get_bot(), q.message.chat_id, eksik)
    if data == "ref_ok":
        await ref_say(q.get_bot(), uid)
        if ref_gerekli(uid):
            n = len(KULLANICI.get(str(uid), {}).get("ref_liste", []))
            await q.answer(f"📊 Şu an {n}/{REF_SAYI} davet var", show_alert=True)
            t, k = ref_ekran(q.get_bot(), uid)
            return await duzenle(q, t, k)
        await q.answer("🎉 Bot açıldı")
        return await duzenle(q, ana_metin(), ana_kb(uid))
    if ref_gerekli(uid):
        await q.answer(f"🔒 Önce {REF_SAYI} kişi davet etmelisin", show_alert=True)
        t, k = ref_ekran(q.get_bot(), uid)
        return await duzenle(q, t, k)

    if data.startswith(("al:", "yn:", "yd:", "ip:", "tl:", "tn:", "tx:")):
        if data.startswith(("tl:", "tn:")):
            _, plat, dial = data.split(":", 2)
            return await toplu_ver(q, uid, plat, dial, yeni_mesaj=data.startswith("tn:"))
        if data.startswith("tx:"):
            return await toplu_iptal(q, uid, data[3:])
        if data.startswith("al:"):
            _, plat, dial = data.split(":", 2)
            return await numara_ver(q, uid, plat, dial)
        if data.startswith(("yn:", "yd:")):
            eski = data[3:]
            a = ATAMA.get(eski)
            if not a or a.get("uid") != uid:
                return await uyari(q, "⚠️ Bu numara yenilenemez ana menüden yeni numara al")
            return await numara_ver(q, uid, a["plat"], a["dial"], eski=eski, yeni_mesaj=data.startswith("yd:"))
        return await numara_iptal(q, uid, data[3:])

    await q.answer()
    if data == "mn":
        await gonder(q.get_bot(), q.message.chat_id, ana_metin(), ana_kb(uid))
        return
    if data.startswith("pn:"):
        t, k = ulke_sayfasi(data[3:])
        await gonder(q.get_bot(), q.message.chat_id, t, k)
        return
    if data == "menu":
        return await duzenle(q, ana_metin(), ana_kb(uid))
    if data == "na":
        t, k = platform_sayfasi()
        return await duzenle(q, t, k)
    if data.startswith("pl:"):
        t, k = ulke_sayfasi(data[3:])
        return await duzenle(q, t, k)
    if data.startswith("tp:"):
        t, k = ulke_sayfasi(data[3:], toplu=True)
        return await duzenle(q, t, k)
    if data == "stok":
        t, k = stok_sayfasi()
        return await duzenle(q, t, k)
    if data == "live":
        t, k = live_sayfasi()
        return await duzenle(q, t, k)
    if data == "lider":
        t, k = lider_sayfasi()
        return await duzenle(q, t, k)
    if data == "yardim":
        return await duzenle(q, YARDIM, kb([btn("Ana Menü", cb="menu", emoji="🏠")]))
    if data.startswith("adm") and admin_mi(uid):
        return await admin_callback(q, context, uid, data)


async def yedek_yukle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    import io, shutil, zipfile
    msg = update.message
    doc = msg.document
    if doc.file_size and doc.file_size > 20 * 1024 * 1024:
        await msg.reply_text("❌ Dosya çok büyük (en fazla 20 MB)")
        return
    try:
        dosya = await doc.get_file()
        ham = bytes(await dosya.download_as_bytearray())
    except Exception as e:
        await msg.reply_text(f"❌ Dosya indirilemedi: {str(e)[:150]}")
        return
    try:
        if ham[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(ham)) as z:
                adaylar = [i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(".json")
                           and not os.path.basename(i.filename).startswith(".")]
                if not adaylar:
                    raise ValueError("zip içinde .json dosyası yok")
                sec = next((i for i in adaylar if os.path.basename(i.filename).lower() == "state.json"), adaylar[0])
                if sec.file_size > 100 * 1024 * 1024:
                    raise ValueError("zip içindeki json çok büyük")
                ham = z.read(sec)
        d = json.loads(ham.decode("utf-8-sig"))
        if not isinstance(d, dict):
            raise ValueError("bu bir yedek dosyası değil")
        tipler = {"stok": dict, "kullanilan": dict, "atama": dict, "kullanici": dict, "banli": list,
                  "stat": dict, "kanallar": list, "adminler": list}
        bilinen = [k for k in tipler if k in d]
        if not bilinen:
            raise ValueError("bu bir yedek dosyası değil")
        for k in bilinen:
            if not isinstance(d[k], tipler[k]):
                raise ValueError(f"'{k}' alanı bozuk")
        if "banli" in d:
            d["banli"] = [int(x) for x in d["banli"]]
        if "adminler" in d:
            d["adminler"] = [int(x) for x in d["adminler"]]
    except Exception as e:
        await msg.reply_text(f"❌ Yedek okunamadı: {str(e)[:150]}")
        return
    try:
        try:
            durum_kaydet()
            shutil.copyfile(STATE_FILE, STATE_FILE + ".bak")
        except Exception:
            pass
        gecici = os.path.join(DATA_DIR, "yukle_gecici.json")
        with open(gecici, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        durum_yukle(gecici)
        try:
            os.remove(gecici)
        except Exception:
            pass
        durum_kaydet()
    except Exception as e:
        await msg.reply_text(f"❌ Yedek yüklenemedi: {str(e)[:150]}")
        return
    await msg.reply_text(
        "✅ <b>Yedek yüklendi</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"📦 Aktif stok: <code>{sum(platform_ozet().values())}</code>\n"
        f"👥 Kullanıcı: <code>{len(KULLANICI)}</code>   🚫 Banlı: <code>{len(BANLI)}</code>\n"
        f"📢 Zorunlu kanal: <code>{len(KANALLAR)}</code>",
        parse_mode="HTML")


async def mesaj_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    msg = update.message
    if not user or not msg or user.id in BANLI:
        return
    kullanici_kaydet(user)
    if admin_mi(user.id) and context.user_data.get("adm_step") == "duyuru":
        context.user_data["adm_step"] = None
        await msg.reply_text("📤 Duyuru gidiyor bitince haber veririm")
        asyncio.create_task(duyuru_gonder(context, user.id, msg.chat_id, msg.message_id))
        return
    if user.id == OWNER_ID and context.user_data.get("adm_step") == "yedek_yukle":
        if msg.document:
            context.user_data["adm_step"] = None
            return await yedek_yukle(update, context)
        await msg.reply_text("📥 Yedek dosyasını (.json ya da .zip) gönder, vazgeçmek için /iptal")
        return
    adim = context.user_data.get("adm_step")
    if admin_mi(user.id) and adim:
        context.user_data["adm_step"] = None
        return await admin_adim(update, context, adim)


async def iptal_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["adm_step"] = None
    await update.message.reply_text("↩️ İptal edildi")


async def hata_yakala(update, context: ContextTypes.DEFAULT_TYPE):
    e = context.error
    if isinstance(e, BadRequest) and any(k in str(e).lower() for k in ("too old", "query id", "not modified")):
        return
    log.error("İşlenmeyen hata", exc_info=e)


async def _post_init(app):
    global GRUP_Q
    GRUP_Q = asyncio.Queue(maxsize=400)
    app.create_task(api_izle(app), name="api_izle")
    app.create_task(grup_isci(app), name="grup_isci")
    app.create_task(bakim_dongu(app), name="bakim")
    app.create_task(stok_dolum_dongu(app), name="stok_dolum")


async def _post_shutdown(app):
    try:
        durum_kaydet()
    except Exception:
        pass


def main():
    if TOKEN.startswith("Buraya"):
        print("❌ Dosyanın başındaki TOKEN satırına bot tokenini yaz")
        sys.exit(1)
    if not OWNER_ID:
        print("⚠️ ADMIN_ID satırına admin id'ni yaz, yoksa admin paneli açılmaz")
    if any("SENIN-APP" in a["url"] for a in APIS):
        print("❌ Dosyanın başındaki API_URL satırına Render adresini yaz (örn: https://xxx.onrender.com/api/bot)")
        sys.exit(1)
    durum_yukle()
    if not STAT.get("stok_sifirla_v4"):
        STOK.clear()
        BEKLEME.clear()
        STAT["stok_sifirla_v4"] = True
        STAT["son_dolum"] = time.time()
        kirli()
    app = ApplicationBuilder().token(TOKEN).post_init(_post_init).post_shutdown(_post_shutdown).build()
    app.add_handler(CommandHandler(["start", "menu"], start))
    app.add_handler(CommandHandler("apitest", apitest))
    app.add_handler(CommandHandler("ban", lambda u, c: ban_cmd(u, c, True)))
    app.add_handler(CommandHandler("unban", lambda u, c: ban_cmd(u, c, False)))
    app.add_handler(CommandHandler("iptal", iptal_cmd))
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & ~filters.COMMAND, mesaj_handler))
    app.add_error_handler(hata_yakala)
    print(f"🚀 {BOT_ADI} başlatıldı!", flush=True)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
