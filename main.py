"""@pythonuzmani • Railway • Telegram kanal yedekli sürüm

GitHub deposunun ana dizinine main.py ve Dockerfile yükle. Tek kopya çalıştır.
Railway Volume, web adresi veya özel başlangıç komutu gerekmez.
Yedek kanalı
  Telegram'da yalnızca bu bot için özel kanal aç. Başka üye, herkese açık
  kullanıcı adı ve tartışma grubu ekleme. Botu gönderi yayınlama ve düzenleme
  yetkileriyle yönetici yap. Kanalda "başlangıç" yaz ve mesajın bağlantısını
  kopyala. Bu mesajı sabitleme. Davet bağlantısı kullanma.
Railway Variables
  BOT_TOKEN       BotFather anahtarı
  YEDEK_KANAL     https://t.me/c/.../1 biçiminde mesaj bağlantısı veya -100… ID
  BOT_DATA_KEY    En az 32 rastgele karakter. Bu anahtarı güvenle sakla.
  KURULUM_KODU    İlk kurulum için farklı, tek kullanımlık 12–64 karakter.
                  İngilizce harf, rakam, _ ve - kullanabilirsin.
İlk çalıştırmada kanal sahibi olarak botuna özelden /kur ve boşlukla kodunu
gönder. KURULUM_KODU değerini eşleşmeden sonra kaldırabilirsin. Şifreleme
anahtarı olan BOT_DATA_KEY değerini Telegram'a ve GitHub'a yazma, değiştirme.
Bu bot yalnızca kendi kanalına bağlı yedeği doğrular. Sabitlenmiş dosyayı
silme, sabitlemeyi kaldırma veya başka bir mesajı sabitleme. Yeni sürüm
eski Volume kayıtlarını kendiliğinden taşımaz.

Siparişler bellekte işlenir. Her değişiklik grubundan sonra bir kanal belgesi
şifrelenerek güncellenir. İki değişiklik arasında en az 3,1 saniye vardır.
Bot yeniden başlarken en son doğrulanmış sabit kopyayı okur. Dosya bozuksa
veya yanlış anahtar kullanıldıysa durur. Yükleme başarısızsa tekrar dener,
bu sırada yeni işlemler bekler. Kalıcı disk olmadığı için beklenmedik
kesintide en son yüklenmemiş değişiklikler kaybolabilir. Bu tek kopyadır,
sürüm geçmişi sağlamaz. Dosya sınırı 18 MiB. Aktif satıştan önce test et.
Hesabına gelen siparişler için Telegram'da botu satış sohbetlerine bağla.
Yönetici komutu /yedek sabit belgeyi hemen yeniden yazmayı ister.
Müşteri /siparis, /durum, /iptal, /paket, /terms, /privacy, /paysupport
Yönetici /panel, /bekleyen, /yeniden KOD, /katman KOD, /esle KOD 2,3 5
/esle için ilk liste isim, ikinci liste logo katmanları. Boş alan için -.
Şekillere gömülü yazı ve logolar elle inceleme gerektirebilir.
Satıştan önce örnek siparişle kontrol et. İade talepleri satıcıya gider.

"""
import base64, gzip, hashlib, hmac, io, json, math, os, re, secrets
import sqlite3, sys, threading, time, unicodedata, zipfile
import urllib.request as http
import urllib.error as err
from datetime import datetime, timezone, timedelta
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes
from PIL import Image, ImageOps

# Telegram API ve şifreli SQLite kayıtları
LIMIT = 3 * 1024 * 1024
MAX_FILE = 2 * 1024 * 1024

class Uyari(ValueError):
    pass

def compact(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()

class APIError(Exception):
    def __init__(self,method,code=0,delay=0):
        super().__init__(f"Telegram {method} ({code or 'ağ bağlantısı'})")
        self.code=code
        self.delay=delay

class NoRedirect(http.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class Telegram:
    def __init__(self,token):
        if not re.fullmatch(r"[0-9]+:[a-zA-Z0-9_-]{25,}",token):
            raise Uyari("BotFather anahtarının biçimi geçersiz.")
        self.token=token

    def call(self,method,upload=None,**params):
        url="https://api.telegram.org/bot"+self.token+"/"+method
        if upload is not None:
            b=secrets.token_hex(20)
            body=bytearray()
            for k,v in params.items():
                if not isinstance(v,str):v=compact(v).decode()
                body.extend(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
            if method in ("sendDocument","editMessageMedia"):
                field = "document" if method=="sendDocument" else "backup"
                filename, mime = BACKUP_NAME, "application/octet-stream"
            else:
                field, filename, mime = "sticker", "emoji.tgs", "application/x-tgsticker"
            body.extend(f'--{b}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'.encode())
            body.extend(upload)
            body.extend(f"\r\n--{b}--\r\n".encode())
            typ="multipart/form-data; boundary="+b
        else:
            typ="application/json";body=compact(params)
        req=http.Request(url,data=bytes(body),headers={"Content-Type":typ})
        try:
            try:
                with http.build_opener(NoRedirect).open(req,timeout=45 if method in ("getUpdates","sendDocument","editMessageMedia") else 15) as f:
                    obj=json.load(f)
            except err.HTTPError as e:
                try:obj=json.load(e)
                except ValueError: raise APIError(method,e.code) from None
        except (OSError,ValueError):
            raise APIError(method) from None
        if not obj.get("ok"):
            raise APIError(method,obj.get("error_code"),obj.get("parameters",{}).get("retry_after",0))
        return obj["result"]

    def download(self,fid,limit=MAX_FILE):
        info=self.call("getFile",file_id=fid)
        p=info.get("file_path","")
        if not re.fullmatch(r"[A-Za-z0-9._/-]+",p) or ".." in p or info.get("file_size",0)>limit:
            raise Uyari("Dosya indirilemedi veya boyut sınırını aşıyor.")
        try:
            with http.build_opener(NoRedirect).open("https://api.telegram.org/file/bot"+self.token+"/"+p,timeout=45 if limit>MAX_FILE else 15) as f:
                data=f.read(limit+1)
        except OSError:raise APIError("getFile") from None
        if len(data)>limit:raise Uyari("Dosya boyut sınırını aşıyor.")
        return data

class Vault:
    def __init__(self,path,secret):
        self.lock=threading.RLock()
        self.generation=0
        self.con=sqlite3.connect(path,check_same_thread=False)
        self.con.execute("CREATE TABLE IF NOT EXISTS data (k TEXT PRIMARY KEY, body BLOB, expiry INTEGER)")
        material=HKDF(algorithm=hashes.SHA256(),length=64,salt=None,info=b"emoji-satis-v1").derive(secret.encode())
        self.aes=AESGCM(material[:32]);self.salt=material[32:]
        check=self.con.execute("SELECT body FROM data WHERE k='check'").fetchone()
        if check:
            try:self.unpack("check",check[0])
            except Exception:raise Uyari("Kayıt anahtarı eşleşmiyor. Eski anahtarını veya doğru veri klasörünü kullan.") from None
        else:self.write("check",True,0)

    def key(self,k):
        return hmac.digest(self.salt,k.encode(),"sha256").hex()

    def unpack(self,k,x):
        return json.loads(self.aes.decrypt(x[:12],x[12:],k.encode()))

    def write(self,k,v,expiry):
        nonce=os.urandom(12)
        data=nonce+self.aes.encrypt(nonce,compact(v),k.encode())
        with self.lock,self.con:
            self.con.execute("INSERT OR REPLACE INTO data VALUES (?,?,?)",(k,data,expiry))
            if k != self.key("offset"): self.generation+=1

    def put(self,k,v,ttl=0):
        self.write(self.key(k),v,int(time.time()+ttl) if ttl else 0)

    def get(self,k,default=None):
        k=self.key(k)
        with self.lock:
            row=self.con.execute("SELECT body FROM data WHERE k=? AND (expiry=0 OR expiry>?)",(k,time.time())).fetchone()
            return default if row is None else self.unpack(k,row[0])

    def drop(self,k):
        with self.lock,self.con:
            if self.con.execute("DELETE FROM data WHERE k=?",(self.key(k),)).rowcount:self.generation+=1

    def sweep(self):
        with self.lock,self.con:
            if self.con.execute("DELETE FROM data WHERE expiry>0 AND expiry<=?",(time.time(),)).rowcount:self.generation+=1

    def close(self):
        self.con.close()


# Tek bir özel kanal mesajında doğrulanmış, şifreli yedek.
BACKUP_LIMIT = 18 * 1024 * 1024
UNPACK_LIMIT = 48 * 1024 * 1024
BACKUP_FORMAT = b"EmojiSatis\x01"
BACKUP_NAME = "emoji-satis.esb"


class BackupFailure(Exception):
    """Kalıcı kopyayı korumak için güncelleme tüketimini durdur."""


def channel_id(raw):
    value = raw.strip()
    if re.fullmatch(r"-[0-9]{13,16}", value) and int(value) < -1_000_000_000_000:
        return int(value)
    match = re.fullmatch(r"(?:https?://)?t\.me/c/([1-9][0-9]{0,12})/[0-9]+(?:\?[^ ]*)?", value)
    if match:
        return -(1_000_000_000_000 + int(match.group(1)))
    raise Uyari("YEDEK_KANAL için özel kanalın mesaj bağlantısını (https://t.me/c/…/…) veya -100… kimliğini kullan. Davet bağlantısı geçersiz.")


class ChannelBackup:
    def __init__(self, tg, db, bot_id, channel, secret):
        self.tg, self.db = tg, db
        self.bot_id, self.channel = bot_id, channel
        self.aad = BACKUP_FORMAT + compact([bot_id, channel])
        self.box = AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                              info=self.aad).derive(secret.encode()))
        self.message = None
        self.file_uid = None
        self.generation = -1
        self.last_edit = 0.0
        self.last_bytes = 0
        self.force = False
        self.uncertain = None

    def current(self, check_rights=False):
        channel = self.tg.call("getChat", chat_id=self.channel)
        if (channel.get("id") != self.channel or channel.get("type") != "channel"
                or channel.get("username") or channel.get("active_usernames")
                or channel.get("linked_chat_id")):
            raise BackupFailure("Yedek için herkese kapalı, tartışma grubu bağlı olmayan ayrı bir Telegram kanalı kullan.")
        if check_rights:
            rights = self.tg.call("getChatMember", chat_id=self.channel, user_id=self.bot_id)
            if (rights.get("status") != "administrator" or not rights.get("can_post_messages")
                    or not rights.get("can_edit_messages")):
                raise BackupFailure("Botu yedek kanalında gönderi yayınlama ve düzenleme izinleriyle yönetici yap.")
        return channel.get("pinned_message")

    @staticmethod
    def document(msg):
        doc = (msg or {}).get("document") or {}
        if not doc.get("file_id") or not doc.get("file_unique_id") or not msg.get("message_id"):
            raise BackupFailure("Sabitlenmiş mesajda geçerli bir yedek belgesi yok. Başka hiçbir mesaj değiştirilmedi.")
        if doc.get("file_size", 0) > BACKUP_LIMIT:
            raise BackupFailure("Kanal yedeği 18 MB sınırını aşıyor.")
        return doc

    def encode(self):
        # Telegram'a ham SQLite dosyası, Telegram anahtarı veya kurulum kodu gönderilmez.
        with self.db.lock:
            now = int(time.time())
            rows = [[k, self.db.unpack(k, body), expiry] for k, body, expiry in
                    self.db.con.execute("SELECT k,body,expiry FROM data WHERE k!='check' AND (expiry=0 OR expiry>?) ORDER BY k", (now,))]
            raw = compact({"v": 1, "ts": now, "rows": rows})
        if len(raw) > UNPACK_LIMIT:
            raise BackupFailure("Kayıtlar tek yedek için çok büyük. Önceki yedek korunuyor.")
        nonce = os.urandom(12)
        out = BACKUP_FORMAT + nonce + self.box.encrypt(nonce, gzip.compress(raw, compresslevel=3, mtime=0), self.aad)
        if len(out) > BACKUP_LIMIT:
            raise BackupFailure("Şifreli yedek 18 MB sınırını aştı. Önceki yedek korunuyor.")
        return out

    def decode(self, data):
        try:
            n = len(BACKUP_FORMAT)
            if len(data) > BACKUP_LIMIT or not data.startswith(BACKUP_FORMAT):
                raise ValueError()
            packed = self.box.decrypt(data[n:n+12], data[n+12:], self.aad)
            with gzip.GzipFile(fileobj=io.BytesIO(packed)) as z:
                raw = z.read(UNPACK_LIMIT + 1)
            if len(raw) > UNPACK_LIMIT:
                raise ValueError()
            obj = json.loads(raw)
            if obj.get("v") != 1 or not isinstance(obj.get("rows"), list):
                raise ValueError()
            rows = {}
            for k, value, expiry in obj["rows"]:
                if not re.fullmatch("[a-f0-9]{64}", k) or k in rows or type(expiry) is not int or expiry < 0:
                    raise ValueError()
                rows[k] = (value, expiry)
            owner, exp = rows[self.db.key("owner")]
            if type(owner) is not int or owner <= 0 or exp != 0:
                raise ValueError()
            return rows
        except Exception:
            raise BackupFailure("Yedek doğrulanamadı. BOT_DATA_KEY, bot kimliği ve sabitlenmiş dosyayı kontrol et. Üzerine yazılmadı.") from None

    def restore(self):
        msg = self.current(check_rights=True)
        if not msg:
            return False
        doc = self.document(msg)
        data = self.tg.download(doc["file_id"], limit=BACKUP_LIMIT)
        rows = self.decode(data)
        if self.db.get("owner") is not None:
            raise BackupFailure("Dolu oturumun üzerine yedek yüklenemez.")
        for key, (value, expiry) in rows.items():
            self.db.write(key, value, expiry)
        self.message, self.file_uid = msg["message_id"], doc["file_unique_id"]
        self.last_bytes = len(data)
        self.generation = self.db.generation
        self.db.sweep()
        return True

    def caption(self):
        stamp = datetime.now(timezone(timedelta(hours=3))).strftime("%d.%m.%Y • %H:%M:%S")
        return "🔐 Emoji satış yedeği\n" + stamp + " (Türkiye)\nBu dosyayı silme ve sabitlemeyi kaldırma."

    def mark(self, msg, size, generation):
        doc = self.document(msg)
        self.message = msg["message_id"]
        self.file_uid = doc["file_unique_id"]
        self.generation = generation
        self.last_edit = time.monotonic()
        self.last_bytes = size
        self.uncertain = None
        self.force = False

    def initialize(self):
        if self.message or not self.db.get("owner") or self.current(check_rights=True):
            raise BackupFailure("İlk yedek için boş sabitleme alanı ve doğrulanmış yönetici gerekiyor.")
        generation = self.db.generation
        data = self.encode()
        msg = self.tg.call("sendDocument", chat_id=self.channel, disable_notification=True,
                           disable_content_type_detection=True, upload=data, caption=self.caption())
        self.document(msg)
        try:
            self.tg.call("pinChatMessage", chat_id=self.channel, message_id=msg["message_id"], disable_notification=True)
            pinned = self.current()
            if not pinned or pinned.get("message_id") != msg["message_id"]:
                raise BackupFailure("Yedek mesajının sabitlendiği doğrulanamadı.")
            doc = self.document(pinned)
            if self.tg.download(doc["file_id"], limit=BACKUP_LIMIT) != data:
                raise BackupFailure("İlk yedek indirme denetimi başarısız.")
        except Exception:
            raise BackupFailure("İlk yedek gönderildi. Kanalda doğru yedek mesajını sabitle, bot izinlerini kontrol et ve yeniden başlat.") from None
        self.mark(pinned, len(data), generation)

    def changed(self):
        return self.force or self.db.generation != self.generation

    def sync(self):
        if not self.changed():
            return False
        if not self.message:
            raise BackupFailure("Kanal yedeği oluşturulmadan kayıt yazılamaz.")
        pause = self.last_edit + 3.1 - time.monotonic()
        if pause > 0:
            time.sleep(pause)
        pinned = self.current()
        if not pinned or pinned.get("message_id") != self.message:
            raise BackupFailure("Yedek sabitlemesi değişmiş. Eski yedeği yeniden sabitle. Başka bir mesajın üzerine yazılmadı.")
        doc = self.document(pinned)
        if doc["file_unique_id"] != self.file_uid:
            if self.uncertain:
                previous, version = self.uncertain
                actual = self.tg.download(doc["file_id"], limit=BACKUP_LIMIT)
                if actual == previous:
                    self.mark(pinned, len(previous), version)
                    return True
            raise BackupFailure("Kanal dosyası dışarıdan değişti. Aynı bot için yalnızca bir servis çalıştır. Uzak kayıt korunuyor.")
        version = self.db.generation
        data = self.encode()
        media = {"type":"document", "media":"attach://backup", "caption":self.caption(),
                 "disable_content_type_detection":True}
        self.uncertain = (data, version)
        result = self.tg.call("editMessageMedia", chat_id=self.channel, message_id=self.message,
                              media=media, upload=data)
        if not isinstance(result, dict) or result.get("message_id") != self.message:
            raise BackupFailure("Telegram doğru yedek mesajının güncellendiğini doğrulamadı.")
        self.mark(result, len(data), version)
        return True



# TGS animasyonları
def read_source(data, filename="dosya.tgs"):
    if len(data) > MAX_FILE:
        raise Uyari("Dosya 2 MB sınırını aşıyor.")
    if data.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if len(z.infolist()) > 80:
                raise Uyari("ZIP çok fazla dosya içeriyor.")
            files = [p for p in z.infolist() if not p.is_dir() and "__MACOSX" not in p.filename
                     and not p.filename.split("/")[-1].startswith(".") and not (p.flag_bits & 1)
                     and p.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED)]
            picks = [p for p in files if p.filename.lower().endswith(".json")
                     and p.filename.lower().split("/")[-1] not in ("manifest.json","metadata.json")]
            picks = picks or [p for p in files if p.filename.lower().endswith(".tgs")]
            if len(picks) != 1:
                raise Uyari("ZIP içinde tek bir animasyon JSON veya TGS dosyası olmalı.")
            with z.open(picks[0]) as f:
                data = f.read(LIMIT+1)
    if data.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
            data = f.read(LIMIT+1)
    if len(data) > LIMIT:
        raise Uyari("Açılmış animasyon çok büyük.")
    a = json.loads(data.decode("utf-8-sig"))
    if not isinstance(a,dict) or a.get("w")!=512 or a.get("h")!=512 or a.get("fr")!=60 or not a.get("layers"):
        raise Uyari("512×512, 60 FPS hareketli bir TGS veya Lottie JSON gerekli.")
    if not (0 < a["op"]-a.get("ip",0) <= 180):
        raise Uyari("Animasyon en fazla 3 saniye olmalı.")
    # Sadece sınırlı vektör verisi. Görsel/uzak kaynak ve ifadeleri kabul etme.
    def validate(x,depth=0):
        if depth>64:
            raise Uyari("Çok karmaşık animasyon.")
        if isinstance(x,dict):
            if isinstance(x.get("x"),str) or x.get("ef") or x.get("masksProperties") or x.get("ddd")==1 or x.get("ty") in ("rp","mm","gs","sr"):
                raise Uyari("Bu animasyon desteklenmeyen efekt veya katman içeriyor.")
            for v in x.values(): validate(v,depth+1)
        elif isinstance(x,list):
            for v in x: validate(v,depth+1)
        elif isinstance(x,float) and not math.isfinite(x):
            raise Uyari("Geçersiz sayı.")
    validate(a)
    assets = a.get("assets",[])
    refs = {x["id"]:x["layers"] for x in assets if "layers" in x}
    if len(refs)!=len(assets) or len(refs)>128:
        raise Uyari("Resim ve dış kaynak içeren animasyonlar desteklenmiyor.")
    visits=0
    def walk(layers,stack=()):
        nonlocal visits
        for layer in layers:
            visits+=1
            if visits>1200 or len(stack)>20 or layer.get("ty") not in (0,3,4,5):
                raise Uyari("Katman düzeni bu şablonda desteklenmiyor.")
            if layer.get("ty")==0:
                ref=layer["refId"]
                if ref not in refs or ref in stack: raise Uyari("Bozuk kompozisyon.")
                walk(refs[ref],stack+(ref,))
    walk(a["layers"])
    return a

def fingerprint(a):
    return hashlib.sha256(compact(a)).hexdigest()

def temiz_ad(name):
    name=" ".join(unicodedata.normalize("NFC",name).split())
    if not 1<=len(name)<=16 or any(c not in ABC for c in name) or not any(c.isalnum() for c in name):
        raise Uyari("1–16 karakterlik bir isim yaz. Türkçe veya Latin harfleri, rakam, boşluk, nokta, alt çizgi ve tire kullanabilirsin.")
    return name

def val(k): return {"a":0,"k":k}
def fill(c): return {"ty":"fl","c":val(c),"o":val(100),"r":1,"bm":0}
def rect(x,y,w,h,r=0): return {"ty":"rc","p":val([x,y]),"s":val([w,h]),"r":val(r),"d":1}
def tr(): return {"ty":"tr","p":val([0,0]),"a":val([0,0]),"s":val([100,100]),"r":val(0),"o":val(100),"sk":val(0),"sa":val(0)}
def group(items): return {"ty":"gr","it":items+[tr()],"bm":0}
def layer(idx,items,op,ip=0):
    return {"ty":4,"ind":idx,"ddd":0,"ks":{"p":val([0,0,0]),"a":val([0,0,0]),"s":val([100]*3),"r":val(0),"o":val(100)},
            "ip":ip,"op":op,"st":0,"sr":1,"bm":0,"shapes":items}

def letter_shapes(name,box,color):
    x,y,w,h=box
    widths=[ABC[c][0] for c in name]
    ys=[v[1] for c in name for path in ABC[c][1] for v in path["v"]]
    top,bot=min(ys),max(ys)
    scale=min(w/sum(widths),h/max(1,bot-top))
    xx=x-scale*sum(widths)/2
    yy=y-scale*(top+bot)/2
    shapes=[]
    for c in name:
        width,paths=ABC[c]
        for path in paths:
            obj={"c":True}
            for key in ("i","o","v"):
                vx,vy=(xx,yy) if key=="v" else (0,0)
                obj[key]=[[round(a*scale+vx,2),round(b*scale+vy,2)] for a,b in path[key]]
            shapes.append({"ty":"sh","ks":val(obj),"d":1})
        xx+=width*scale
    return [group(shapes+[fill(color)])]

def logo_shapes(data,box):
    # Basit şeffaf logoyu bitişik renk bölgelerinden oluşan vektörlere dönüştür.
    if len(data)>MAX_FILE: raise Uyari("Logo 2 MB'tan küçük olmalı.")
    with Image.open(io.BytesIO(data),formats=("PNG","WEBP")) as img:
        if img.width*img.height>4000000 or getattr(img,"is_animated",False):
            raise Uyari("En çok 4 megapiksellik hareketsiz logo gönder.")
        im=ImageOps.exif_transpose(img).convert("RGBA")
    alpha=im.getchannel("A")
    if not alpha.getbbox() or alpha.getextrema()[0]>32:
        raise Uyari("Arka planı şeffaf bir PNG veya WebP logo gönder.")
    im=im.crop(alpha.getbbox())
    im.thumbnail((96,96),Image.Resampling.LANCZOS)
    pix=im.convert("RGB").quantize(colors=8,dither=Image.Dither.NONE).convert("RGB")
    x,y,w,h=box
    s=min(w/im.width,h/im.height)
    runs={}; active={}
    for j in range(im.height):
        row={}
        i=0
        while i<im.width:
            if im.getpixel((i,j))[3]<120:
                i+=1;continue
            rgb=pix.getpixel((i,j)); start=i
            while i<im.width and im.getpixel((i,j))[3]>=120 and pix.getpixel((i,j))==rgb: i+=1
            k=(rgb,start,i)
            if k in active:
                row[k]=active[k]; row[k][3]+=1
            else:
                row[k]=[start,j,i-start,1]
                runs.setdefault(rgb,[]).append(row[k])
        active=row
    if not runs or sum(map(len,runs.values()))>800:
        raise Uyari("Logo çok ayrıntılı veya boş. Az renkli, şeffaf ve sade bir sürüm gönder.")
    out=[]
    for rgb,regions in runs.items():
        paths=[rect(round(x+(i+rw/2-im.width/2)*s,2),round(y+(j+rh/2-im.height/2)*s,2),
                    round(rw*s*1.001,2),round(rh*s*1.001,2)) for i,j,rw,rh in regions]
        out.append(group(paths+[fill([round(v/255,4) for v in rgb]+[1])]))
    return out

def nodes(a):
    """Düzenlenebilir katmanları ve alt grupları aynı sırayla numaralandır."""
    result={}
    def visit(ls,parent=()):
        for item in ls:
            if item.get("ty") not in (0,4,5,"gr"):continue
            n=str(len(result)+1)
            result[n]=(item,parent)
            visit(item.get("shapes",item.get("it",[])),parent+(n,))
    visit(a["layers"])
    for asset in a.get("assets",[]):visit(asset["layers"])
    return result

def slots(a,custom=None):
    out={}
    entries=nodes(a)
    for n,(obj,parents) in entries.items():
        nm=str(obj.get("nm","")).lower().replace("i\u0307","i").replace("ı","i")
        words=set(re.findall(r"[a-zçöşü]+",nm))
        if words & {"logo","logotype","amblem","logom","логотип"} or "логотип" in nm:out[n]="logo"
        elif obj["ty"]==5 or words & {"isim","ad","name","text","yazi","username","nickname","nick","isimler","kullaniciadi","yourname","isimlik"}:out[n]="ad"
    if custom:
        if any(n not in entries or k not in ("ad","logo") for n,k in custom.items()):
            raise Uyari("Katman numaralarını kontrol et.")
        out.update(custom)
    # Ana katman değişiyorsa içindeki gruplar zaten kalkar.
    for n in list(out):
        if any(p in out for p in entries[n][1]):del out[n]
    return out

def describe(a):
    return "\n".join(f"{n} · {'  '*len(p)}{str(o.get('nm','adsız'))[:45]} ({o['ty']})" for n,(o,p) in nodes(a).items())

def static(prop,default):
    if isinstance(prop,dict) and not prop.get("a") and "k" in prop:return prop["k"]
    return default

def bounds(obj,a):
    """Hedefin yerel koordinatını koru. Basit vektör, metin ve precomp."""
    white=[1,1,1,1]
    if obj["ty"]==0:
        asset=next(q for q in a["assets"] if q["id"]==obj["refId"])
        w=obj.get("w") or asset.get("w") or 512
        h=obj.get("h") or asset.get("h") or 512
        return (w/2,h/2,w*.94,h*.94),white
    if obj["ty"]==5:
        t=obj["t"]["d"]["k"][0]["s"]
        h=t.get("s",72)*.76
        w=max(1.5*h,min(460,len(t.get("t",""))*h*.85))
        x,y=t.get("ps",[0,0])[:2]
        return (x+{0:w/2,1:-w/2}.get(t.get("j",0),0),y-h/2,w,h),t.get("fc",white)[:3]+[1]
    pts=[];colors=[]
    def add_items(items,offset=(0,0),factor=(1,1)):
        def point(v):
            pts.append((offset[0]+factor[0]*v[0],offset[1]+factor[1]*v[1]))
        for s in items:
            ty=s.get("ty")
            if ty=="gr":
                trans=next((k for k in s["it"] if k["ty"]=="tr"),{})
                pos=static(trans.get("p"),[0,0]);anc=static(trans.get("a"),[0,0]);sc=static(trans.get("s"),[100,100])
                fac=[factor[i]*sc[i]/100 for i in range(2)]
                off=[offset[i]+pos[i]*factor[i]-anc[i]*fac[i] for i in range(2)]
                add_items(s["it"],off,fac)
            elif ty in ("el","rc"):
                x,y=static(s.get("p"),[0,0])[:2];w,h=static(s.get("s"),[0,0])[:2]
                point([x-w/2,y-h/2]);point([x+w/2,y+h/2])
            elif ty=="sh":
                shape=static(s.get("ks"),{})
                if not shape and s.get("ks",{}).get("a"):
                    shape=s["ks"]["k"][0].get("s",[{}])[0]
                for v in shape.get("v",[]):point(v)
            elif ty=="fl":
                col=static(s.get("c"),white)
                colors.append(col[:3]+[1])
    add_items(obj.get("it",obj.get("shapes",[])))
    if not pts:raise Uyari("Bu katmanın sınırları bulunamadı. Farklı bir katman seçilmeli.")
    xs,ys=zip(*pts);w=max(xs)-min(xs);h=max(ys)-min(ys)
    if min(w,h)<.01:raise Uyari("Boş hedef katman.")
    return ((max(xs)+min(xs))/2,(max(ys)+min(ys))/2,w,h),colors[0] if colors else white

def pack(a):
    data=gzip.compress(compact(a),compresslevel=9,mtime=0)
    if len(data)>65536:raise Uyari("TGS 64 KB sınırını aşıyor. Daha sade bir logo veya animasyon gerekli.")
    return data

def render(a,targets,name=None,logo=None):
    # 'a' tek kullanımlık bir belgedir.
    if not targets or len(targets)>32:raise Uyari("Şablonun düzenlenebilir katmanlarını kontrol etmek gerekiyor.")
    entries=nodes(a)
    for n,role in targets.items():
        obj=entries[n][0]
        box,color=bounds(obj,a)
        items=letter_shapes(temiz_ad(name or ""),box,color) if role=="ad" else logo_shapes(logo,box)
        if obj["ty"]=="gr":
            tf=next((k for k in obj["it"] if k["ty"]=="tr"),tr())
            obj.clear();obj.update(ty="gr",it=items+[tf],bm=0)
        else:
            keep={k:obj[k] for k in ("ind","ks","ip","op","st","sr","parent","bm","ddd","hd") if k in obj}
            obj.clear();obj.update(keep,ty=4,shapes=items)
    refs={q["id"]:q for q in a.get("assets",[])};used=set()
    def collect(ls):
        for item in ls:
            if item["ty"]==5:raise Uyari("Dönüştürülmeyen yazı var.")
            if item["ty"]==0 and item["refId"] not in used:
                used.add(item["refId"]);collect(refs[item["refId"]]["layers"])
    collect(a["layers"])
    a["assets"]=[v for k,v in refs.items() if k in used]
    for k in ("fonts","chars","markers","meta","metadata"):a.pop(k,None)
    def strip(v):
        if isinstance(v,list):
            for i in v:strip(i)
        elif isinstance(v,dict):
            for k in ("nm","mn","cl","ln"):v.pop(k,None)
            for i in v.values():strip(i)
    strip(a)
    a["tgs"]=1
    final=pack(a)
    tag=[group([rect(256,54,218,63,23),fill([.12,.08,.32,1])])]+letter_shapes("ÖRNEK",(256,54,162,40),[1,1,1,1])
    a["layers"].insert(0,layer(1+max(x.get("ind",0) for x in a["layers"]),tag,a["op"],a.get("ip",0)))
    return final,pack(a)


# Siparişler ve ödeme
PRICE=200
DAY=86400
BRAND="@pythonuzmani"
TERMS=("Hareketli özel emoji başına 200 ⭐. Paket adı Telegram adını ve @pythonuzmani imzasını taşır. "
       "Paket bağlantısına erişen başkaları da paketi görebilir ve kullanabilir. Özel emoji kullanımı Premium gerektirebilir. "
       "Yalnızca düzenleme ve paylaşma hakkına sahip olduğun tasarımları gönder. Önizlemedeki isim, logo ve animasyonu kontrol et. "
       "Ödeme doğrulanınca ÖRNEK damgası olmayan paket bağlantısı gönderilir. Teslim sorunu, düzeltme ve iade için /paysupport veya @pythonuzmani. "
       "Sipariş desteğini satıcı verir.")
PRIVACY=("Bu otomatik asistan yalnızca sipariş için gönderilen dosyaları Telegram üzerinden alır. "
         "Taslaklar son işlemden itibaren 24 saat, ödenen siparişin kullanıcı kimliği, işlem kaydı ve bağlantısı destek için 30 gün şifreli tutulur. "
         "Kesintilerden sonra geri yüklemek için siparişler satıcının özel Telegram kanalında şifreli olarak yedeklenir. Taslağı kapatmak için /iptal, diğer veriler ve yayımlanan paket için @pythonuzmani. Telegram'daki dosyalar ve paketler ayrıca kalabilir.")
HELP="Sipariş ve ödeme desteği için @pythonuzmani ile iletişime geç. Sipariş kodunu paylaşabilirsin. Giriş kodu veya şifre gönderme."
ASK_FILE="Hareketli özel emojiyi tek başına veya bir TGS, JSON ya da tek animasyonlu ZIP dosyası olarak gönder."
def fold(text):
    return text.lower().replace("i\u0307","i").replace("ı","i").strip()
def public_name(user):
    s=" ".join("".join(c for c in user.get("first_name","") if not unicodedata.category(c).startswith("C")).split()) or "Emoji"
    return s.encode("utf-16-le")[:88].decode("utf-16-le",errors="ignore").strip()
def valid_business(c,owner):
    return c and c.get("is_enabled") and c.get("user",{}).get("id")==owner and c.get("rights",{}).get("can_reply")
def file_for(tg,m):
    doc=m.get("document")
    if doc:
        if not doc.get("file_name","").lower().endswith((".json",".tgs",".zip")):
            raise Uyari(ASK_FILE)
        return tg.download(doc["file_id"])
    item=m.get("sticker")
    if not item:
        ids=[x["custom_emoji_id"] for x in m.get("entities",[]) if x["type"]=="custom_emoji"]
        if len(ids)!=1:raise Uyari(ASK_FILE)
        hits=tg.call("getCustomEmojiStickers",custom_emoji_ids=ids)
        if len(hits)!=1:raise Uyari(ASK_FILE)
        item=hits[0]
    if not item.get("is_animated") or item.get("is_video"):
        raise Uyari("Bu görsel TGS değil. Video, sabit resim veya standart emoji yerine hareketli vektör emoji gönder.")
    return tg.download(item["file_id"])

def read_art(data):
    try:return read_source(data)
    except Uyari:raise
    except Exception:raise Uyari("Dosya okunamadı. Geçerli bir animasyon gönder.") from None

def enc(data):return base64.b64encode(data).decode("ascii")
def dec(data):return base64.b64decode(data)

class Shop:
    def __init__(self,tg,db,username,owner,backup=None):
        self.backup=backup
        self.tg=tg;self.db=db;self.username=username;self.owner=owner
        self.lock=threading.RLock()

    def say(self,uid,biz,text):
        kw={"business_connection_id":biz} if biz else {}
        return self.tg.call("sendMessage",chat_id=uid,text=text,link_preview_options={"is_disabled":True},**kw)

    def tell(self,s,text):
        return self.say(s["uid"],s["biz"],text)

    def admin(self,text):
        try:self.say(self.owner,None,text)
        except APIError: print("Yöneticiye bildirim ulaştırılamadı.",flush=True)

    def save(self,s):
        ttl=30*DAY if s["step"] in ("paid","sent","refund") else DAY
        self.db.put("order:"+s["id"],s,ttl)
        self.db.put("user:"+str(s["uid"]),s["id"],ttl)

    def active(self,uid):
        return self.db.get("order:"+self.db.get("user:"+str(uid),""))

    def connect(self,c):
        if c.get("user",{}).get("id")!=self.owner:return
        usable=bool(valid_business(c,self.owner))
        self.db.put("business",c["id"] if usable else "")
        self.admin("İşletme sohbetleri bağlandı. Bir müşterinin /siparis yazması yeterli." if usable else "İşletme yanıt yetkisi kapalı.")

    def source(self,m,s):
        a=read_art(file_for(self.tg,m))
        key=fingerprint(a)
        mapping=self.db.get("map:"+key)
        s.update(raw=enc(gzip.compress(compact(a))),source=key,targets=slots(a,mapping))
        if not s["targets"]:
            self.manual(s,a)
        else:self.next_input(s)

    def manual(self,s,a):
        s["step"]="review";self.save(s)
        self.tell(s,"İsim veya logo alanları kesin belirlenemedi. Tasarım satıcının incelemesine ayrıldı. Ödeme alınmadı. Başka tasarım için /degistir.")
        self.admin(f"Şablon incelemesi • {s['id']}\nKatmanlar için /katman {s['id']}\n"
                   f"Örnek komut /esle {s['id']} 2,3 5\nÖnce isim, sonra logo numaraları. Boş alan için - kullan.")

    def next_input(self,s):
        roles=s["targets"].values()
        if "ad" in roles and not s.get("name"):
            s["step"]="name";msg="Emojide hangi isim yazsın? Sadece ismi ya da “kendi adım” yaz."
        elif "logo" in roles and not s.get("logo"):
            s["step"]="logo";msg="Yeni logonu arka planı şeffaf PNG veya WebP olarak dosya biçiminde gönder. Sade, az renkli logolar daha iyi görünür."
        else:
            self.preview(s);return
        self.save(s);self.tell(s,msg)

    def preview(self,s):
        a=read_art(dec(s["raw"]))
        try:
            final,preview=render(a,s["targets"],s.get("name"),dec(s["logo"]) if s.get("logo") else None)
        except Exception:
            self.manual(s,a);return
        kw={"business_connection_id":s["biz"]} if s["biz"] else {}
        try:
            file=self.tg.call("uploadStickerFile",user_id=self.owner,sticker_format="animated",upload=final)
            self.tg.call("sendSticker",chat_id=s["uid"],protect_content=True,upload=preview,**kw)
        except APIError as e:
            if e.code!=400:raise
            self.manual(s,a);return
        s["candidate"]=file["file_id"]
        s.pop("logo",None)
        s["step"]="preview";self.save(s)
        i=len(s["items"])+1
        self.tell(s,f"Önizleme {i}/{s['count']} • ÖRNEK işareti teslimde kalkacak.\n"
                    "Eski isim veya logo kalmışsa /incele yaz. Başka tasarım için /degistir, aynı tasarımı yeniden düzenlemek için /duzelt, onaylamak için /tamam.")

    def accept(self,s):
        if s["candidate"] in s["items"]:raise Uyari("Aynı emoji pakete iki kez eklenemez. /degistir ile farklı bir tane seç.")
        s["items"].append(s["candidate"])
        for key in ("candidate","name","logo","raw","source","targets"):s.pop(key,None)
        if len(s["items"])<s["count"]:
            s["step"]="file";msg=f"{len(s['items'])+1}. emoji • {ASK_FILE}"
        else:
            s["step"]="confirm"
            msg=(f"{s['title']}\n{s['count']} × {PRICE} ⭐ = {s['amount']} ⭐\n\n{TERMS}\n\n"
                 "Şartları okuduysan, görselleri kullanma hakkın varsa ve tüm önizlemeler doğruysa /onay yaz. Vazgeçmek için /iptal.")
        self.save(s);self.tell(s,msg)

    def invoice(self,s):
        if not s.get("invoice"):
            link=self.tg.call("createInvoiceLink",title="Kişiye özel emoji",description=f"{s['count']} hareketli emoji • {s['title']}",
                              payload=s["id"],currency="XTR",provider_token="",prices=[{"label":"Emoji paketi","amount":s["amount"]}])
            s.update(step="invoice",invoice=link);self.save(s)
            save_pending(self)
        self.tell(s,f"Sipariş {s['id']} • {s['amount']} ⭐\nÖdeme bağlantın\n{s['invoice']}\nTelegram ödemeyi doğruladığında paket bağlantın gelecek.")

    @staticmethod
    def matches(s,uid,p):
        return bool(s and s["uid"]==uid and p.get("currency")=="XTR" and p.get("total_amount")==s["amount"]
                    and p.get("invoice_payload")==s["id"] and len(s.get("items",[]))==s["count"])

    def checkout(self,q):
        with self.lock:
            s=self.db.get("order:"+q.get("invoice_payload",""))
            ok=self.matches(s,q["from"]["id"],q) and s["step"] in ("invoice","checkout")
            if ok and s["step"]=="checkout" and s.get("query")!=q["id"] and time.time()<s["until"]:ok=False
            if ok:
                s.update(step="checkout",query=q["id"],until=time.time()+900)
                self.save(s)
        kwargs={} if ok else {"error_message":"Bu sipariş ödenmiş, işlemde veya geçersiz. /durum yaz."}
        self.tg.call("answerPreCheckoutQuery",pre_checkout_query_id=q["id"],ok=bool(ok),**kwargs)

    def paid(self,uid,p):
        with self.lock:
            sid=p.get("invoice_payload","")
            s=self.db.get("order:"+sid)
            charge=p.get("telegram_payment_charge_id")
            if not charge:return
            if s and s.get("charge")==charge:
                if s["step"]=="paid" and sid not in self.db.get("pending",[]):
                    self.db.put("pending",self.db.get("pending",[])+[sid],30*DAY)
                return
            if not self.matches(s,uid,p) or s["step"] not in ("invoice","checkout"):
                self.db.put("check:"+charge,{"uid":uid,"payment":p},30*DAY)
                self.admin("Ödeme eşleşmedi. Telegram işlem kaydını incele, gerekirse iade et. Sipariş "+sid[:24])
                return
            s.update(step="paid",charge=charge,paid_at=int(time.time()),attempts=0)
            self.save(s)
            self.db.put("last:"+str(uid),sid,30*DAY)
            self.db.put("pending",list(set(self.db.get("pending",[])+[sid])),30*DAY)
        self.deliver(s)

    def deliver(self,s):
        if s["step"]!="paid":return
        key=s["pack"]
        try:
            if not s.get("link"):
                if s.get("creating"):
                    try:found=self.tg.call("getStickerSet",name=key)
                    except APIError as e:
                        if e.code!=400:raise
                        found=None
                    if found:
                        if found["title"]!=s["title"] or len(found["stickers"])!=s["count"]:raise APIError("paket",409)
                        s["created"]=True
                if not s.get("created"):
                    s["creating"]=True;self.save(s)
                    save_pending(self)
                    self.tg.call("createNewStickerSet",user_id=self.owner,name=key,title=s["title"],sticker_type="custom_emoji",
                                 stickers=[{"sticker":f,"format":"animated","emoji_list":["✨"]} for f in s["items"]])
                s["link"]="https://t.me/addemoji/"+key
                self.save(s)
            msg=f"Ödemen alındı • {s['amount']} ⭐\n{s['title']}\n{s['link']}\nSipariş {s['id']} • /paysupport"
            try:self.tell(s,msg)
            except APIError:
                if not s["biz"]:raise
                self.say(s["uid"],None,msg)
            s["step"]="sent"
            for k in ("items","invoice","query","until","creating"):s.pop(k,None)
            self.save(s)
            self.admin(f"Teslim edildi • {s['id']} • {s['count']} emoji • {s['amount']} ⭐")
        except APIError as e:
            s["attempts"]+=1
            s["retry_at"]=time.time()+max(e.delay,min(3600,15*2**min(s["attempts"],8)))
            self.save(s)
            if s["attempts"] in (1,5,10):
                self.admin(f"Ödeme alındı, teslim bekliyor • {s['id']} • {e}\n/yeniden {s['id']}")
                try:self.tell(s,f"Ödeme alındı. Teslim yeniden denenecek. Tekrar ödeme yapma. /durum • {s['id']}")
                except APIError:pass

    def retry(self):
        pending=self.db.get("pending",[])
        keep=[]
        for sid in pending:
            s=self.db.get("order:"+sid)
            if s and s["step"]=="paid":
                if s.get("retry_at",0)<=time.time() and s.get("attempts",0)<10:self.deliver(s)
                if s["step"]=="paid":keep.append(sid)
        if pending!=keep:self.db.put("pending",keep,30*DAY)

    def management(self,text):
        cmd,*args=text.split()
        if cmd=="/yedek":
            if self.backup:self.backup.force=True
            else:self.admin("Kanal yedeği yapılandırılmadı.")
            return
        if cmd=="/panel":
            self.admin("İşletme bağlantısı "+("açık" if self.db.get("business") else "kapalı")+
                       f". Emoji {PRICE} ⭐. Kanal yedeğini yenile /yedek. Bekleyen teslim sorgusu /bekleyen. Şablon /katman KOD ve /esle KOD 2,3 5. Tekrar /yeniden KOD.")
            return
        if cmd=="/bekleyen":
            ids=[k for k in self.db.get("pending",[]) if self.db.get("order:"+k,{}).get("step")=="paid"]
            self.admin("Bekleyen teslimler\n"+(", ".join(ids) or "Yok"));return
        if not args:raise Uyari("Sipariş kodu gerekli.")
        s=self.db.get("order:"+args[0])
        if not s:raise Uyari("Sipariş bulunamadı.")
        if cmd=="/yeniden" and s["step"]=="paid":
            self.deliver(s);return
        if s["step"]!="review":raise Uyari("Bu sipariş inceleme aşamasında değil.")
        a=read_art(dec(s["raw"]))
        if cmd=="/katman":
            try:self.tg.call("sendSticker",chat_id=self.owner,upload=pack(a),protect_content=True)
            except (APIError,Uyari):self.admin("Orijinal önizleme görüntülenemedi.")
            desc=describe(a)
            for j in range(0,min(len(desc),15000),3500):self.admin(desc[j:j+3500])
            return
        if cmd!="/esle" or len(args)!=3:raise Uyari("Kullanım /esle KOD 2,3 5")
        targets={n:k for arg,k in zip(args[1:],("ad","logo")) if arg!="-" for n in arg.split(",")}
        s["targets"]=slots(a,targets)
        if not s["targets"]:raise Uyari("En az bir hedef seç.")
        self.db.put("map:"+s["source"],targets,30*DAY)
        for k in ("name","logo","candidate"):s.pop(k,None)
        self.next_input(s)
        self.admin("Eşleme kaydedildi. Aynı şablonda 30 gün uygulanır.")

    def message(self,m):
        u=m.get("from",{});uid=u.get("id");biz=m.get("business_connection_id")
        if not uid or m.get("chat",{}).get("type")!="private" or u.get("is_bot") or m.get("sender_business_bot") or m.get("is_from_offline"):return
        if m.get("successful_payment") and not biz:
            self.paid(uid,m["successful_payment"]);return
        if m["chat"]["id"]!=uid:return
        if biz:
            if uid==self.owner:return
            if self.db.get("business")!=biz:
                c=self.tg.call("getBusinessConnection",business_connection_id=biz)
                if not valid_business(c,self.owner):return
                self.db.put("business",biz)
        text=m.get("text","").strip()
        cmd=fold(text)
        if cmd.startswith("/kur "):return
        say=lambda t:self.say(uid,biz,t)
        if uid==self.owner and not biz and cmd.split(" ")[0] in ("/panel","/bekleyen","/katman","/esle","/yeniden","/yedek"):
            self.management(text);return
        if cmd in ("/support","/paysupport","/destek"):say(HELP);return
        if cmd in ("/privacy","/gizlilik"):say(PRIVACY);return
        if cmd in ("/terms","/sartlar"):say(TERMS);return
        s=self.active(uid)
        if cmd in ("/paket","/durum"):
            prev=self.db.get("order:"+self.db.get("last:"+str(uid),""))
            if prev and prev["step"]=="sent" and (cmd=="/paket" or not s or s["step"]=="sent"):
                say(prev["title"]+"\n"+prev["link"]);return
            if s and s["step"]=="paid":
                self.deliver(s);return
            if s and s["step"]=="invoice":self.invoice(s);return
            if s and s["step"]=="checkout" and time.time()>=s["until"]:
                say("Ödeme gelmedi. /ode ile tekrar deneyebilir veya /iptal yazabilirsin.");return
            stages={"name":"İsim bekleniyor.","logo":"Logo bekleniyor.","file":ASK_FILE,"review":"Satıcı inceliyor.",
                    "checkout":"Ödeme sonucu bekleniyor.","preview":"Önizlemeyi kabul için /tamam yaz.","confirm":"Şartları görmek için /terms, kabul için /onay yaz.",
                    "count":"Kaç emoji istediğini yaz."}
            say((s["id"]+" • "+stages.get(s["step"],"Tamamlandı.")) if s else "Açık sipariş bulunamadı. /siparis");return
        if s and s["step"]=="sent":s=None
        if s and s["biz"]!=biz:return
        if cmd=="/iptal":
            with self.lock:
                s=self.active(uid)
                if s and (s["step"] in ("paid","sent") or (s["step"]=="checkout" and time.time()<s["until"])):
                    say("İşlem başladı veya ödeme alındı. /durum veya /paysupport");return
                if s:self.db.drop("order:"+s["id"]);self.db.drop("user:"+str(uid))
            say("Açık taslak kapatıldı.");return
        if not s:
            if cmd in ("çikartma","çikarma","sticker","cikartma","/sticker"):
                say("Çıkartmalar için fiyat ve tasarım desteği @pythonuzmani. Otomatik sipariş şu anda özel emojiler için açık.");return
            start=re.fullmatch(r"(?:(\d{1,2})\s*(?:adet\s*)?)?(?:emoji|özel emoji|emoji siparişi|emoji siparisi|/siparis|/emoji)(?: istiyorum| almak istiyorum)?[.!]?",cmd)
            ids=[ent["custom_emoji_id"] for ent in m.get("entities",[]) if ent.get("type")=="custom_emoji"]
            wants_name=any(word in cmd for word in ("adimi","ismimi","isim yaz","ismim","adim ","logo ekle","logomu"))
            has_example=len(ids)==1 and wants_name
            if not start and not has_example and (biz or cmd!="/start"):return
            sid=secrets.token_hex(10)
            s=dict(uid=uid,biz=biz,id=sid,title=public_name(u)+" | "+BRAND,items=[],step="count",
                   pack="ep"+sid+"_by_"+self.username)
            if has_example:s["first_emoji"]=ids[0]
            self.save(s)
            say(f"Merhaba! Ben {BRAND} otomatik emoji asistanıyım. Bir hareketli emoji {PRICE} ⭐. Önce önizleme, ardından ödeme ve paket bağlantısı.\n"
                "Sipariş dışında özel bilgi gönderme. /privacy • /terms • /iptal\nKaç emoji istersin? (1–10)")
            if not start or not start[1]:return
            cmd=start[1]
        step=s["step"]
        if step=="count":
            match=re.fullmatch(r"([0-9]{1,2})(?:\s*adet)?(?:\s*emoji)?",cmd)
            if not match or not 1<=int(match[1])<=10:raise Uyari("1 ile 10 arasında adet yaz.")
            n=int(match[1]);s.update(count=n,amount=n*PRICE,step="file")
            first=s.pop("first_emoji",None)
            self.save(s)
            if first:
                say(f"Toplam {n*PRICE} ⭐. Gönderdiğin emojiyi kontrol ediyorum.")
                self.source({"entities":[{"type":"custom_emoji","custom_emoji_id":first}]},s)
            else:say(f"Toplam {n*PRICE} ⭐. {ASK_FILE}")
            return
        if cmd=="/degistir" and step in ("file","name","logo","preview","review"):
            for k in ("raw","source","targets","name","logo","candidate"):s.pop(k,None)
            s["step"]="file";self.save(s);say(ASK_FILE);return
        if step=="file":
            self.source(m,s)
        elif step=="name":
            if cmd in ("kendi adim","kendi adimi yaz","adimi yaz","/adim"):text=public_name(u)
            text=re.sub(r"^(?:adım|adim|ismim)\s*[:=]?\s+", "", text, flags=re.I)
            s["name"]=temiz_ad(text);self.next_input(s)
        elif step=="logo":
            doc=m.get("document",{})
            if not doc.get("file_name","").lower().endswith((".png",".webp")):raise Uyari("Şeffaf PNG veya WebP logoyu dosya olarak gönder.")
            logo=self.tg.download(doc["file_id"])
            try:logo_shapes(logo,(256,256,200,200))
            except Uyari:raise
            except Exception:raise Uyari("Şeffaf PNG ya da WebP dosyası okunamadı.") from None
            s["logo"]=enc(logo);self.next_input(s)
        elif step=="preview":
            if cmd=="/tamam":self.accept(s)
            elif cmd=="/incele":self.manual(s,read_art(dec(s["raw"])))
            elif cmd=="/duzelt":
                for k in ("name","logo","candidate"):s.pop(k,None)
                self.next_input(s)
            else:say("Onay için /tamam, düzenleme için /duzelt, satıcı incelemesi için /incele yaz.")
        elif step=="confirm":
            if cmd=="/onay":self.invoice(s)
            else:say("Koşullar için /terms, kabul ediyorsan /onay, iptal için /iptal.")
        elif step=="invoice" and cmd in ("/onay","/ode"):self.invoice(s)
        elif step=="checkout" and cmd=="/ode" and time.time()>s.get("until",0):
            self.invoice(s)
        elif step=="paid" and cmd=="/yeniden":self.deliver(s)

    def handle(self,update):
        if "pre_checkout_query" in update:self.checkout(update["pre_checkout_query"]);return
        if "business_connection" in update:self.connect(update["business_connection"]);return
        m=update.get("business_message") or update.get("message")
        if not m:return
        try:self.message(m)
        except Uyari as e:self.say(m["chat"]["id"],m.get("business_connection_id"),str(e))


# Railway başlatma ve güncellemeler
TYPES = ["message", "business_connection", "business_message", "pre_checkout_query"]


def pairing(tg, db, username, backup=None):
    owner = db.get("owner")
    if owner:
        return owner
    code = os.getenv("KURULUM_KODU", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{12,64}", code):
        raise Uyari("İlk kurulum için Railway Variables altında KURULUM_KODU ayarla (12–64 harf veya rakam, - ve _ kullanılabilir).")
    print(f"İlk eşleşme bekleniyor. Kendi hesabından https://t.me/{username} adresine özelden /kur ve seçtiğin kodu gönder.", flush=True)
    while True:
        updates = tg.call("getUpdates", offset=db.get("offset", 0), timeout=20, allowed_updates=TYPES)
        for up in updates:
            m = up.get("message", {})
            user = m.get("from", {})
            uid = user.get("id")
            chat = m.get("chat", {})
            ok = (uid and not user.get("is_bot") and chat.get("type") == "private"
                  and uid == chat.get("id") and not m.get("forward_origin")
                  and hmac.compare_digest(m.get("text", "").strip().encode(), ("/kur " + code).encode()))
            if m.get("successful_payment") and backup:
                raise BackupFailure("Bekleyen ödeme var ancak eski yedek bulunamadı. Önce eski sabit yedeği geri getir.")
            if ok and backup:
                member=tg.call("getChatMember",chat_id=backup.channel,user_id=uid)
                ok=member.get("status") in ("creator","administrator")
            if ok:
                db.put("owner", uid)
                db.put("offset", up["update_id"] + 1)
                if not backup:tg.call("sendMessage", chat_id=uid, text="Yönetici eşleşti. Telegram ayarlarından satış sohbetlerini bağla ve yanıt yetkisi ver. Durum için /panel. Kurulum mesajını silebilirsin.")
                return uid
            db.put("offset", up["update_id"] + 1)


def save_pending(shop):
    """Yeni bir offset ile Telegram'a dönmeden önce kayıt değişikliklerini koru."""
    target = shop.backup
    if not target:
        return
    manual = target.force
    failures = 0
    while target.changed():
        try:
            target.sync()
        except (APIError, BackupFailure, Uyari, OSError) as ex:
            failures += 1
            if failures == 1:
                reason = str(ex) if isinstance(ex, (APIError,BackupFailure,Uyari)) else "Ağ sorunu"
                warn = "Kanal yedeği güncellenemedi. Yeni işlemler bekliyor. " + reason
                print(warn, flush=True)
                shop.admin(warn)
            time.sleep(max(getattr(ex,"delay",0), min(60, 3 * 2**min(5,failures-1))))
    if failures:
        shop.admin("Yedek bağlantısı düzeldi. Sipariş işlemleri devam ediyor.")
    if manual:
        shop.admin(f"Şifreli kanal yedeği güncellendi • {target.last_bytes:,} bayt")


def process_batch(shop, updates):
    db = shop.db
    # Telegram, sonraki getUpdates çağrısının offset değeriyle onay alır.
    # Kanal kopyası yazılmadan sıradaki isteğe geçilmez.
    for up in updates:
        m = up.get("message") or up.get("business_message") or {}
        try:
            shop.handle(up)
        except APIError as exc:
            print(str(exc), flush=True)
            if m.get("successful_payment"):
                raise
            if m and exc.code not in (403,429) and "chat" in m:
                try:
                    shop.say(m["chat"]["id"],m.get("business_connection_id"),
                             "İşlemi kontrol etmek için /durum yaz veya kısa süre sonra tekrar dene.")
                except APIError:
                    pass
        except Exception as exc:
            print("Güncelleme işlenemedi",type(exc).__name__,flush=True)
            if m.get("successful_payment"):
                raise
        db.put("offset", up["update_id"]+1)
    save_pending(shop)


def poll(shop):
    tg, db = shop.tg, shop.db
    last_sweep = last_retry = 0
    while True:
        try:
            now = time.monotonic()
            if now-last_sweep >= 120:
                db.sweep()
                last_sweep = now
            if now-last_retry >= 8:
                shop.retry()
                last_retry = now
            save_pending(shop)
            updates = tg.call("getUpdates", offset=db.get("offset",0), timeout=10,
                              allowed_updates=TYPES, limit=20)
            process_batch(shop, updates)
        except APIError as exc:
            if exc.code in (401,409):
                raise Uyari("Anahtar geçersiz veya aynı bot birden çok yerde çalışıyor.") from None
            print(str(exc), flush=True)
            time.sleep(max(3,exc.delay))


def main():
    token = os.getenv("BOT_TOKEN","").strip()
    if not token:
        raise Uyari("Railway Variables bölümüne BOT_TOKEN ekle.")
    channel = channel_id(os.getenv("YEDEK_KANAL",""))
    secret = os.getenv("BOT_DATA_KEY","").strip()
    if len(secret)<32 or secret==token or secret==os.getenv("KURULUM_KODU","").strip():
        raise Uyari("BOT_DATA_KEY için bot anahtarından ve kurulum kodundan farklı, en az 32 karakterlik rastgele bir gizli değer belirle.")
    tg = Telegram(token)
    me = tg.call("getMe")
    print("Bot doğrulandı: @"+me["username"],flush=True)
    if not me.get("can_connect_to_business"):
        print("İşletme sohbetleri için BotFather'da Secretary Mode / Business Mode seçeneğini aç.")
    if tg.call("getWebhookInfo").get("url"):
        raise Uyari("Etkin webhook bulundu. Mevcut bağlantıya dokunulmadı. Ayrı bir satış botu kullan.")
    db = Vault(":memory:",secret)
    target = ChannelBackup(tg,db,me["id"],channel,secret)
    loaded = target.restore()
    if not loaded and not os.getenv("KURULUM_KODU","").strip():
        raise BackupFailure("Sabit yedek yok. Önceki yedeği yeniden sabitle. Sadece ilk kurulumda KURULUM_KODU ekle.")
    owner = pairing(tg,db,me["username"],target)
    if not loaded:
        target.initialize()
        tg.call("sendMessage",chat_id=owner,text="Yönetici eşleşti. Şifreli yedek kanala sabitlendi. Kurulum mesajını silip Railway'den KURULUM_KODU değerini kaldırabilirsin. /panel • /yedek")
    else:
        print("Kanal yedeği doğrulandı ve kayıtlar belleğe yüklendi.",flush=True)
    shop = Shop(tg,db,me["username"],owner,backup=target)
    print("Bot hazır. Telegram üzerinden /siparis ile başla.",flush=True)
    poll(shop)



# DejaVu Sans Bold vektör konturları. Yalnızca sıkıştırılmış JSON verisi.
# Copyright: Copyright (c) 2003 by Bitstream, Inc. All Rights Reserved.
#  Bitstream Vera is a trademark of Bitstream, Inc.
#  DejaVu changes are in public domain.
# License: bitstream-vera
#  Permission is hereby granted, free of charge, to any person obtaining a copy
#  of the fonts accompanying this license ("Fonts") and associated
#  documentation files (the "Font Software"), to reproduce and distribute the
#  Font Software, including without limitation the rights to use, copy, merge,
#  publish, distribute, and/or sell copies of the Font Software, and to permit
#  persons to whom the Font Software is furnished to do so, subject to the
#  following conditions:
#  .
#  The above copyright and trademark notices and this permission notice shall
#  be included in all copies of one or more of the Font Software typefaces.
#  .
#  The Font Software may be modified, altered, or added to, and in particular
#  the designs of glyphs or characters in the Fonts may be modified and
#  additional glyphs or characters may be added to the Fonts, only if the fonts
#  are renamed to names not containing either the words "Bitstream" or the word
#  "Vera".
#  .
#  This License becomes null and void to the extent applicable to Fonts or Font
#  Software that has been modified and is distributed under the "Bitstream
#  Vera" names.
#  .
#  The Font Software may be sold as part of a larger software package but no
#  copy of one or more of the Font Software typefaces may be sold by itself.
#  .
#  THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS
#  OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF MERCHANTABILITY,
#  FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF COPYRIGHT, PATENT,
#  TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL BITSTREAM OR THE GNOME
#  FOUNDATION BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, INCLUDING
#  ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL, OR CONSEQUENTIAL DAMAGES,
#  WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF
#  THE USE OR INABILITY TO USE THE FONT SOFTWARE OR FROM OTHER DEALINGS IN THE
#  FONT SOFTWARE.
#  .
#  Except as contained in this notice, the names of Gnome, the Gnome
#  Foundation, and Bitstream Inc., shall not be used in advertising or
#  otherwise to promote the sale, use or other dealings in this Font Software
#  without prior written authorization from the Gnome Foundation or Bitstream
#  Inc., respectively. For further information, contact: fonts at gnome dot
#  org.
# 
ABC = json.loads(gzip.decompress(base64.b64decode(
    b"H4sIAAAAAAACA+19WbcsOVbeX2HVCy8ZXpoH3phsg22MsRnsohfLXXUbPDYGGjOs/u9of9/ekjIy8wz3ZnVXrT4vJxU6CoVC"
    b"Ie3h24P++av//tVvfO1jC5ev//mr/zHKX7uL+9Hl61gvR8ij4C5H6uP3iE5rjpzQ5Ejlgn+5S434cT/60eWrn0onR81sE9tF"
    b"u0nyE/0llPFbKv49ejhS03tnD38vPZSaLkd2aVRnJ82K3JdSvxwxS23qo0HA3SX4UXQyltql2MIotiJjL9GK0tno/ZuvfuPv"
    b"/uZnn35+me97+NqvxmB/5a7ocD+ua7yUiv96J889xsOKl4Lv8ebulC9BWndORRkv4WUO8pja6Gezo9ZL119ct/GKY0A2lbfD"
    b"GlN2KXj+GGAMeL4v2lm4HIUzeng8pY9S8Tfvd+SKrvKYrrI/fozT59lw1I6Xs4LUBBfwn9FvW5/LB/kGJUpTlJ1Ou/0eHh+w"
    b"9DaKMsBU+yWgeR8zU/HFxv9ilGYhjI9bsHKKfPLqq/WzF7Gm6pj7o1V5UG7jto6FEOto0Jp05sfnOxpuQ9G7ju/j5ZU8JhAP"
    b"8T6hjWOj0PblIuUfy14ZC3HulTlpyV9y0ZUhfSTHa/1/svmWeXCY7jQ+1GhiX3lvWKxh1a5ZtR4W1sOKPqzOL1HLmMXAT5+S"
    b"LLWMl3Kyn3K36uZkY6Bxa/Kg3IPUymxk2etsi9roy/2d42wRcu21tYC912XmQRtQhe8yaI3tLcz8mPiS7+6+nZ7I50EzbMmw"
    b"9TN6ZsdjNvAoeTyfPgc09/H9h1wTHrx8z1ysCW/C5e7XCgnyUXrjOOqcWNZ7rGBpj+XNTppNqy82w9Krr2H+DuqAp7JZzuW8"
    b"/L6R5Rd8WstPSElYezuPOWAPvBzLOBstcCTdY7tjqKNCP1/2F8+FFi8xrr5kn3oWMMLxXO/4f98yiY5UCS0+jCgcGVvnRLwO"
    b"UO2opOvAGLcB5EvWD4hBji4w6lzspQ5fF/Eb1XhleXl+5vlwGdDBEclNGKXWRaxle7PxYpNwOVI2NsbFICjyAeUzNND7WmWX"
    b"dMwG9w4YUPFzl3CjJWsbSPijFHOYHUdQWi3jGYOz8a4YuVpClp2CdkIN2T0qew/a0Jah3E0Cdloo397Qqbl/XtoBmCGypro2"
    b"l27kbXM5LiDdgAduCi/wq2veNfZ70duiv+poEYlruuHdoqQkNvbxeky2V1HUHeRDP104beFmS2zDWr0urlyyfoCQ5xYO8wNI"
    b"Jfe7NLQPUIXHgD7coY5HLW/nDXdJ/rt4w4sPm0JVn7yh1ckbMCF8UdSSNaCtsoYwa4c8NRd90B5Oq+8TJcq+SZRjjut5IeQx"
    b"uwnCi8pO4wmXgIoWKS2q9JCVZLSslChebJP7RlrivRKPKYkJnyWzvbcw+6VBsgwXDEGlVWzdRQKP8UCKV6NAGhmc9e4DZAQj"
    b"NREDm4TW6/cYVxcdg4pJHV8xcmFCQPWQFaMVQUsC5KFagsm1ndIuaEkQ4TymNMsQ+LrMmtwUupGSco+UyI6B/FPdJvMMKiIr"
    b"vD3m82MlJQ9RiZcyYH6OQTHjNssczhG7fd/SdW0OBtNO3LYHCKyU10UASdgarpocl4WItkyBurLtacH9ZHQ0qPNJg9n/Bqcs"
    b"WCb8dTL4lr9jIGRTh0/x4u6uMuGtyqEuvj/lsfIi2CQiuOV+nk18UtI9liN4ZfV+louT/TSIIlQRELPeVjlgyzV/XW5lNl9F"
    b"zKyv81f/JR9+lbSXQGF7L+Op0UubhCVTYr4v+PzlmZ895laOX9mDb5NbkULEunErb0JJKXdnWUjM0aGIqGI1qD6koTGIELZF"
    b"YMLJULGWNOOVAC8l7jAxd2d7dWd7ph1g4Kxq69XsrnsLwrcp/OCjHtUGl1WEU212bL9CFoq94PXTQSb055UEJkk6IUwS21J4"
    b"Hz5gKMZBwSPBqlHZSVaVR+bJYl3vxmg6tHf2z/Wg7Pr6ggR1sJgI8bsMqpZATtJ4TgpUEsesgLFICcspCW+oWM6jmwBa3AaV"
    b"96Gth8Z7RE7XMzhqNiZLsiUUO1wpYIPJsg1ei5cL+kjnVhQ/hRWnxWzuPYlVV9zaOLDsPLwOOTCmPIcojMAZtw4F20B0iYi5"
    b"ImenJFUDezjtrb/C3hoy8c6ts3+BBI1PQpZBnjg+EUTY6CdfWEpHeAMd9aY+xklYX8Y/JiXEJz/GzGBAh0j6YN+HSCaenyxP"
    b"3pPr6/JvMjXTm5oZuqE3HJOx8WZsC2Wn4r79ikRixRxYGwTlCEaZKU7J2hzcrZkw2WrVtTumwC1V3L9ZZ7zsCmx1YVNg48bu"
    b"AcPcgThkCchdj3mpe8DsbjVpDpDbmgNc5fUiDwWOL3nog1kZ0lCaMyfl09v/z1ffnruIev+jFT32qhLr/mjUPhtaV9t96JFr"
    b"SbZ99O+Y1wOlNKSqGPCqzuim7KtVClQgihb8IBQe4ic6D9+vz/K/oFGU11bl2/++TVd9Uz+vv12lAJ/WR/OR6ArlK5HNCqQU"
    b"nxyJaFd8HPcniAQPN42U//fTd+39d3k4gP8z7gyyiCbiEOWtuMZU7pi0uABjURbxgNUc/mKgnmwD7SKT8oGqYsIMTr0j8nu9"
    b"JU97xkJgX1cBBg9T3c+0FwiOdSGSY2cW4HtB+c9kFfXywJ4goKFyLv6g3QEunnVj0mpSTIu/K/8TcvPzLh3heMeHd23sW3hc"
    b"VHgwhgVEiIxZNxYn2uwQIEjroO0CgfIZgJkykkbxDuKV73UqcyjjnYvfCmNaE8syCvBILWMdjL6FNZJyicCvDNFH1wyX8yFD"
    b"THJWpui/fvUZLc+uqnwsZa2C7dceHrHW9fuQwio23MKUaxubq/UAepTr/rxH/u8PWdKqPwxJK3yHktaLy+H9ktZPsRxcnctB"
    b"Vb2J6W0wX9AvPYb6AObzAkYsFaQvS1E7NStLq8Sj2gPokcYkAQsU+SYIWE7IN0FAkBFpS+S7tVnbxcar4GLTHu6hpRtu165A"
    b"fJNitM7aSbOFAiZqwA5VNg2rab9pOu/eHkz47vRgHczVhMxvKyS0Y3Y8gAw1A3kib1UnRdG4YHU7GhfYwWlt/PUZ8HjZSnZ5"
    b"hinubTLRUwxxV6a2ZRCjVi+bbZVeo8LPtNDdQwVes99eXrMBrz35ovX2beaAZeB9k8328h5j8GkJ/r/zEnyKFeKnT7OM3CIk"
    b"L9ooLu+wfTxUfd5mHuOSvzaPvQY4XvnOfIaJ7K1YobsL832pLeyzcT7uc2kjpdMK/BtZgW4Q5ZNnUri0JQSJdXiyMP8G2F5m"
    b"J6qRyaksQ61djCrrI4j+ghUCxyd8jh6WCfP1JwnfwwcC0aOxhuwoXcJZ58KGbFyRwoYa/JoaQHW8XpEGtS5BxZd3CypEfxs4"
    b"Wi8nQUX100QLNf8R+/mb/C1dEJZtT0xjuwvCWAUYWYn2sWi7c6asBHODAjy92fWxaaN9yaR8svC1KFs2RxB+fLrdTCf7liC8"
    b"0diYzd4Cg5MIzoX+W0sxK4lwrLMd2zwJ8Riw7rYa7zkz0JKPkjdnhqm4pYvambiB0u5L5W3c41X1TT2GOUgYV9TEjsUS6cM+"
    b"q5i9QTg9pQrOblbnLOPFBzZs3rRooT6B8yuEzoQb3CWGHbxxme5tfl+TaXeMkIsGVL4Bi0Z1EdWVdroEZAxCk6BPE6wWLTf2"
    b"KWqjtsCQ17nUZN/l5gn3C+OCBNOn21ruhZMZxTNNDaCXA7ZIlCJGFWX9hkgHu+UOGOT9I6mjdK76oKi+ncYQQVgiOegYSUrm"
    b"46a6AMzItdPKgK1TaEULc+s0CI53/DD+bsxjr/1dsBX0et82k9Id5alNsT75J0FdsHCMZz+wUw4y6ZcMV94Hj2XZ2z5FevXE"
    b"SZagqe1ltS1Kk60Y21w/AQuseninmhC3FZ02xEeUGxr2vwjt7AVF9h3qXjLbpMunsgz79F1/dqvJP1LkRQr1ukO96dD0n5nf"
    b"WRYx1vChTG3Tod+i2EOF1g28AKiXPrw6rV56MJh6TNuF5vxMGiWkK27Wqjgl4JfZa1I753JNVb1+QxtIX+CeC56EorGqcC47"
    b"CDdZ9KsK6D172L6L2cUSBWA4mVHUkz0buE+FidBvogkFjDQEBiCI1YpTJoHn53bhtIWbLSkrQcHDsAYpI6kXHLDfAKN/D+h6"
    b"EOr3QtfvhahtWuOy3Me27O9FZj+Cu0Mjn0j0tt6buXZUf4vw/n95kdafh8F/F3j8vQnZRKK0ra3iMCHgDH3tf5GM9iUgS4ZQ"
    b"c6qLcPkW1jT7HIp5DXCzYIYprFV1n4xA9E9z+g9YHME/eU6fO5s2jwl+ArQ7r5dPm5RZMrZoMxx2zuKGpjYBdXPN5v+E6fL+"
    b"Mu9X536vEs6dlfiPn7OlZHcSMnbxIedt5H5Darrk903mMcQjz+iIsYlSf0SnnXGbfneOQ94271puBcuwcGm5XYXazEihKqBQ"
    b"xrvGQm+IoCY/YWWrRJtfHFyUpSSOw/SaGMpJTao4pxtQ4J9k6v1TiMCXL9LJSPzV9k2nC40MEP2JcgKrtzKJu/2M/zjD9yke"
    b"ePNtOs3Gb8ps5JY/czY+bwaWeN6nn2DCsFGMvSrmqS7gkLxoOHEiXtuFOXB539rbrPCPxjulPOCaid6K1YqIzhiC8s1a+i3M"
    b"XjkTP5GBQl0i6YwY8g+Go/8Qvqf30ZsJGnxoL3EG4fadSncAYoEigQwQOlR7dYOCbEAAKYMXbOV+7QZ7ipAYe1Y964HrxE7R"
    b"SPGa21dSNTY2dRN3irnCp3Lz0b/zSl30HXpmEeSiDiPCdSLeJ9UFKDcaF2iieImtKF3ceR9R2UnlYP5U7yV4nckXr3hY74+I"
    b"pCzTYio+tAGgbwt7FgU5MXRKO/dwcz1G7/W+gD0omPLci3ZNJG70nHcakWF0JuxNII5cXfZ2ovky1GlPFmpKRt/mr22dikgu"
    b"3UbiHzjeRTtm9APckihZdX+jFP421v3gQtfrfgZaKS419Ivx8nxPKrDHqhoSbV9gBJmWDD4uCb10yvG6lmBXNZwM6/yYVcsV"
    b"0W6SztLmvSj4gwEsfNocgAxKP6Z4nzAAbNXp29h9BqF4iyos3SyJcxBjXDpST385vbYIgL45ac/vCws14X4vES0qVhA4oPsv"
    b"yWKwsDHWqpEKyhgdtXC/fN+wLN9J7SV1Gfm8F7XLk4ESPAv0j/ZgynRedjNKDdWxBWtNLsNeqNWy+3hrDfodWTHVuRf4zDEk"
    b"hGqQgK4iWs5ze0C6ZUdQcBChTVcG5GGBRo/psD/JO2kedS3QiD5di1kcRFPIjKNzKaL60B/rJaxuuiJLN6+wHNrjiNXKUsWA"
    b"ZFuvdQzihppOUIweJ/DNj1HDCO+zr2Ab3Aclxo6xnaM7W33eCAl3SXOc0mPec4crb3QCgIXRCYl2Ghd02o9kJVyRGWvH0WyV"
    b"hVvqrOEfiYAs7gh0inUi9aW2IR03LFzKvwsxufcfhHKxz5sPkJCvLrZlt5c7PUVw914ucTG1VdRVKqRrLz+cwX/9vBl8orT7"
    b"C5iphzPyb2RGSjvLbKJTkSZ7lTvvcq+hXrEYlPRAIFAE/Jp7GVKu7AOOA2YJZPxic1o1Oq4TfC9qyfH+dTPbIFCJ+9np0x5y"
    b"NYLNiF1EnYo4/SqsA2STPbYwuVq24KZwaSrSALsd429q/jUoP711CahpRxFwT/PUq+wugd3Fibsquwu+LXaX4Lyk7I4Xyu7o"
    b"8x8gHQmmPdkdRWSw0Z3dySAi/Ns6WJwq3/AuzeQQkCYV+S8AF7zFXW7FxiDxbOXTkvy3YI5bUOwPhcxxi25l25bwXNjKU2ML"
    b"5frCWZNZeOd2/j1xGy1Pcht94dUeDuD3Xx0A+GY34OIR+OIsXrDVRw7XSivGhuj3EfWmZtuwhYi96bvR/i1GL6rg4oeZ1AnA"
    b"572o1r5sJT8+IsOD2f9NcMa/I8JQv7+Ozy8uaMoxPrRr2MEumqhLlSkaijFib67PFe6N7bUl9O/BpN17QJi3T8KbXvO9YsV/"
    b"EF9pF9sPDknfZ6HU7aM6YSGlU7aFLUf/0ZBWY7ugbGCBvKnl5VYM+hUaw9+qFXOOs0nOL6yDP3geH/huhLXitxmD2pdKX4rk"
    b"i0RejBJuzQaYw4uz8R8xG2kJakPaszjGo5knG90dZtVhEYFSpY3YhtdTcnql3eUNT7MZous0RYlMOwyzTixRAtWxOXO0Ns0Z"
    b"/mwUc+DVx9asRy/33ExDNAkvAripJuFR2591QeUyQSWsFUeJO/0WCbCalkdNL68+uLLuelpUQkuRohs95wUV1FflP6CUyg2U"
    b"/hD2Tt1/k/5QK12cFsofEo26b4IaS01ify1IURHzoFW+v2X7WCu5r6VtraDzlt61h9qVvlMwLRuON4SFMv9ToGvjjuzb5Cj+"
    b"RY7yONRJXA/1oxV1pYbtGjD6PYqxhXlGVV3K9GGM5T664pMNlC4ntU3vk454Bs0moobxYvWDiGwY9e1n/k9nenAlY2GNF124"
    b"8ZWFW2zhZg2H84EO0Pkmz9TJcSqkYj3Vq56utoDsPfVmE28qbeWZVEDcy4J/yaHRq/lAwtZRiJJL4IUNcTlvNv6jnDcbFBDF"
    b"05HsirEZWeS+rm7fGcU76+klgijOLvRED+6zyW/RCG9KU88lvwj7aF9CfqX8R6A0td7Ye9JFczMVenmRjrVH9h79h3wmvc8S"
    b"Tog9rL9kHJEl2jQpmjgO12LqqfJUVI/ppTNNvt6Re1l6eXOE5LJ/+OkALH5FQh2aWkS6vQ7IAzdhihP1OHclafWquVm+Jq94"
    b"tQn2cNGnY72KzZqBYJF+dUmzodwZuWzOmq0U7mLDueQb0nqynNTdcoK5jio1wifFEQwIcMSOhI6FuhVaVIKDTyAB0QC7TeLO"
    b"NF1Y5SW6ule6iorhH+1g0ZVBnhbmf4Y3V10ahCSkseSHmhbGM05gBtBZasRM2Egk/zD9Nstm6HBbOj7cBI91Gq401jPTZXT8"
    b"xs1zE35LZXdUlnyC7dowSn/hS9i4jrtUt7uWjoWl+SGa9QyY8Eycm4Ux8h36lcNzmkkcsfjc7n7rS6F1UxB0y76R1WiHD3po"
    b"BkT5tTQs+uZZMxSi+5Ysb6LZbRVOm6knpy9iN4dXOJVZfAttz0UnuHH0TZjbnqcQIgRhdV54epxyXvwy8SlZLOBxjCzoZbrE"
    b"ZvHE0KRcwlcYKgn/lu6US4CI0nQERzUND6pNMY0aFbMb44FTODzhQGvpHsenCq0LUIULXReYl0V2IrrpEk2XaMlyM+NApWct"
    b"5R2hM2CcQTzma2WEJWQmMIYAh53knAVyKT/siFTO7saM+V8IjtdfkvPDoiM0plxdEPemD9IqO00lar/2P3QWbt/wjwF2l/iS"
    b"2Q3xKEFp+4xpUTE3xPvkmImp4pY9R6osuV4g67yHYYU9jYhuzpmd5N6MBe8tFRa7P+yJxzaKNyMduTNNj1BXrnb4WGRGykE+"
    b"ihqu56w1y/Z90gb/8EJbRb+SVdmmiFifDAWDb0m/8cT9k891wflc98pt5cW+lBF4uUSCP1cWmh3vggOOeeXcqOx/KrCQZPr7"
    b"ocFCG3xBb0DFO2QaaAwGP55b1Od9evy0GLewwKLge96RI5UpYjeUkF67YJiWZTYhVdNpVv+MUucPxAoKva4WhtlHS7ypjhEV"
    b"e8BTBNFECJrREs4tjKNcc5i2D1MZ9cPwCabEtC8wYanTzP1XiEUtftHMfck82awcYS2q5LZ3gqGESUtc2zE0t+gW4s9K6Fv+"
    b"x6w4JBzGy61F6b/xxfP3zMlx2w/IbXx9wdRPuSwMOvZ4VT57OUYGDy47MR9xhxE6TEjYJ8Q3EuhLLctKKwpTNXWTiOKsmlLs"
    b"qKm7kWa2LPdaqvLPp2X6X6hcp11PxT8F85xonSFkkLA8XjAzhUqZ9alNRwtURzor+jhnRpznY+oPUoYH82wRHSZrFms1cQ55"
    b"MymYokCXVR2mih3zzjUTb2l9edOzl1eUiICmmBfgIDYpGpTerK5PpIOVEYI6p88co9BD9Ddc2N8ukO+XmUog2qFNIWKkXRfV"
    b"izMwboIRriin4E1yNlqysTGU2Q2jBLaym/jxaZ7C58yThAepWk5DY7mkuLxHEetWLJrPXyUvZWyiAiZHb1vaHag22DLOwDvv"
    b"2zuSAABdRSCe5kCtlppe0YuyfP023Y1Ki2V1ZdanPi29OjxqjWN09Zz6KsvWDsy2GlK9KlMZDfNX/4dcohWO3M0jmwVtj26i"
    b"PrUxJDJa7LzSi9iJADXVcsUXIs0ygwZTIK+BYFw3twpHKdCtjK3qUzzUv2R5TpGfRLLBnhZKPC8UvDamVSxARcM4FXaMqjKa"
    b"bC9Rohq6tWvNdTrbzJRGE3IomirJxPcXwhwMrAtciwyoT5Zhkt9UCmGL7a2aPfPQOGVBJeZbMDcj0oSsHAFiHAia8mm6AtOP"
    b"aLxvvUq8cA6WDYrMW55LTQ+ek8YgT8QQGZDuA2xKedM6q8EOTCgWyadLTQBcv8wYtWg8dLXsm95CDKp5KDfraUv2CB2eQbNj"
    b"I4rQwp2JuLJkudyCIoLXQbEG4tNxwTM9MDAiyS9iooE31lY78AQQDfEfZmBmFWgh09Aqr12Ik/d4VeTuyXluJMT9d/r60pOx"
    b"MpsFEVM3aajtKdLcogiYoK1plhNMTAmoDM/+KNAB556CMy4nw7AbzcQCSOVGdEmvUdzXghpqBpyNBRfjjApGtRTfDQL/4plf"
    b"2RVwf2WFRiAlw5xj9NdlOrOwzVZ2+vb2q/9bEShw8r8VIvP7eJ9gqsSbw2aK7Ib0FR2/RteaADTWh1cRMZ4SBJB6agJboaKJ"
    b"G59hT4m8VcXkScfgkP36FxHFtREYhROfVxFVxqzeRl5Dbr27YMSH+kCI4/aOGA9mzdTygRirjggAX96TxiFhuJ3pMOnQ2XGJ"
    b"qZbtc9d0vtANGk7ljmcgYVsHayMk6Mj+PE9GICYvWzKp0d8XS0VSLCw2uXJJ6oeusoaUYo1GDEJpStBM8vawhQRzBGHvqC0M"
    b"P6RrOSQYRAWvrNISwnJaeOW88DRXgxykkDQYpU3fcoablOVRmjaSPW5JK73UVat03SquFJ54Trp5zoKkocfWyHw+sBIzG4EI"
    b"WTVbbcBCRVti1I3xXxNfYVvUSg/3nB/AlrfjQvTwCXUkodFcM7prMGPWdB4zvTV5gAmRWVPcM1f2Snovaki4coQIK3Rls14e"
    b"N1gnxhjXUSLZfOcshwV2Puw7MxKVdthoYUA6PJpEBd++MHud8WGFPs14GCxhFFjLMvMw4/eWDhE7iVinZjAnUO+QhS7Q3YC7"
    b"ikcd8XiO6uywKiYqKsKeOzM1Y+r0mBJIhUp/RU7NGmbCVKFMX2Kx5kC5dQOKdBt4thb8ITR+CRC+yT/5PoZfP1dv+2z0NF75"
    b"b4TzRahMUaNGTvX4bEyntsQclE/v0s7vUr1BZEy44DQdD4Po2i6Njg+ovuokS7hcwU/Wql/idtzZuEyqgM1gPbVaQaI5tGZu"
    b"c5HTC4kd5CumTWndko6gNkwF3bZ5nbWdBMpZbfH3Dx6B7KwyteZs4IE9EiNHN9hmcnhaYXxMTpcsUWq3gEohAkvlKHR/P/Cl"
    b"LHfeUC3rlZA+bilhc7WffUHMN4yI2Z+SGsW9Kqo2Shu1vcV8LVEJwv40e/y+xZ0O0cYsknBZ0EhCksieNRRoyI7eeNPgb4Cg"
    b"e58owDUMgu2UAjU76oUxzpgn9tTlldk/7YCFTu8I2U4WaObU9WMBMtQNmdrUGiIbTckPzubQ85xglAk7qR6MR4kwWsglM9fM"
    b"zExXWf/YSCObrFHUTtdj4s1jkmYPpIIemBaVnhIiPzC5nZ+JgpCIk7XM2MfGjfkRmceEoB1Fs2r1pw3fb/i6v2zMbWMf+cQ9"
    b"JPUK+dtkH/q+Y/moiEneJnFZxj0sv6nibt64h7OPRe5h7K2ky03qqKKGLWO8xtcm5xUbPyPe5qlcM4AEnNdcCRT1zpqZ1auF"
    b"nZzXX4GPi/POcyGSMV7KiMiOE2eeHB6fJ3ASeRrpEsNxPPKRzxQqxTGOWWyD9EcRKS2jVry9BjcvZvHs4H6k8xT/mEJXmZSn"
    b"kyO3IVL3VBVGMN/MNydnOnRVRX26L+M8EMr0Uv89Rb07Qhmjyrd2bxASb540lS/BlioMtHBFaXjbhuQOjt5nMUzuVohIVhKs"
    b"NusTzyijtCb17RaE/TWJpRgb52u5+FdyUdtTIjuCA8OsZl9YRRKnfgt0/gVS94X0nMgS6SiYBXXMbuMHsd9wa7s65ESg7J7z"
    b"eB5wBG9HER22ooZzSoOUbnwuf33cXUJ9yiDArqaRNRjiAivpVrxnx/vznzn3Tf0IOv8IOn9z0PkpfQU6yVsSsxS0oCCG5Fqg"
    b"RW6bbjjooaCy5vhVfCJUTTRG/9xd2hapmojOhKajpdBwOx4EOrz8ISMB5kEby7KLBz+zIWqCSCQuP3svdnNZdDgaMtsZsEGL"
    b"cghRpp2zjLF6VcXouijeMBHSZ5EzHLn8hWDxILMhRNI/RoySmohXJoJHtjlJ8EY3xXRLRcfO9f7TR8jtR8jt9yfkdjm0XzbX"
    b"ZNmVmmbUjrwbNcHy625JKsVTJZX1Pcf1BqnZSuYd1oV2OZ8x80NwCAf7kLVtdi0+ZDJPOIe03ufcaRnOD83NVLu+KpzmZz0S"
    b"ENsN3iP+Si8ctQcClbi9MP0ohLt6C7fIfo7ulxlz+4yTfGB21TnIwZ/KzCHENnfAWBFGvi0fwWkfwWmvBac9Y6nCTKnLs3Z3"
    b"Kmu6K7Q5LdVnPLznnXC0fL7g49nq/k7x+dNHaMJHaMJHaMI7QhN+xVSXFhSAd6a59GiKi9iiop5VZXqL5JKg3pKa6S3iCkm9"
    b"JVfTWyQdA/WWmkxvqdX0lppNbyntvt7ivv3mI3riex098RT+6pcoWIHf72Xlr75+R/zVh42lbkKpXih/9eGxJPqp8jiL7dhC"
    b"UR12E7m76EEbZjHfDswy44KaRsTm5K6weznwPO5Z++kQls2xP81l61u2M5z1WKqgXmu0Y9zEUifLBAqPS1+uB5AvejQ4Bzm6"
    b"yMy9P89M8fXKUhK86k3eXT2coQLrTCwVYm3t525vtpvKXd0PjqjVTu6jblnoHtbmuWI8gCidzhXjaUXJ2vJcMZzyFjQGnudw"
    b"lFXGM5zaVmqcPs597o3t4K0+OWTcDkGhyT6+yFL6maW4t7CUdmYp/pqlpBdZSjuxlPA2llKvWEq4YSn5DkupmvZeDowmS2kC"
    b"YrEUm7GU1I2ljOWkLEW8Q8lSRGYgS5FIZbKUsROVpbhgLEUOaiFLwcr36vF3Hwr7yccx8B/HwH8cA//0Y+Dt3cfCOUN6V/bz"
    b"qLrWUYniLramSGOap9OcdTi9w3qwQ3nDtfKkAzjYg5rf7TTeY0vnzNBLHpoMZUfLhVlWKYSArqcSTPXR+s5V69Qw3edFR3aC"
    b"yCy1uJmm8NSd1t/D8/wv88B0E2R+Uj4OE/04TPTOYaLPELQj0IesB36FUzlGuotULT/54bWtBw75oJ4v+Hi2irfn1QFF+8nH"
    b"oXUfh9Z9HFr3hkPrftVUHWcoejFVRxwxURIMg6qOZGugqpPGcqSqE+Usdag6ku+Sqk4ad1DVkbyNVHXEH46qjihMVHWKnDNE"
    b"1an4B/z8m48T5j5OmHv9hLlncNgEcUhZOsyTe5n8lW2+A/beXNo4euznCz6ere6zd/cJUdWxnUVwJCpTGkC3r2mrObLpZsXO"
    b"6qrx7Kti/r4CYOQVfj3PI6rzlN/U7sfd4dhxiIBIN5SAMqS0DjmDxSSRJizqD2f5FjSzybgtWjG7BybSQeQeHDnmdOO2yS2L"
    b"bfumwLtu1X57LlpSO4cayYpJQXlFxZpw0XdJRnCLF+mDgJYMwV2bWBEWhClPu6Qm67vJLLkH5GazRtrjheVuJlJzViQqqYxS"
    b"fYma281vSKDeLcGj23LLYPo9w3pw6BpQhqEZ0VMGAWlBpb/I4NaAxCNZSf8Qu6r1sxcJjsC3m+eUiVpD4QSJPRoTOgrVaAx0"
    b"ajxjiCpXVR6uDzFdwrFRaF8Sn/q5QT650heGbjV9lodSiHj6MiP7tMwZZZhf6n3WRxjBTkdRzW3/6ZepeP+i5jKENX+Jkjvl"
    b"wrCmD2zJpiy7OZV0KWX9MdvfkzZ+/CFtfEgbXyptPG/RF+RvUgICr1AlIIgB1xXdscpYrgzeXBCp7Yb0wqr/Jnwc3/iZxzf+"
    b"whYCImtp1eWpxWbhJWwLRRGRdlqu8G6u3Eo9zvrks5bvLYRP31+XzGdykjV/OabNVr95rtY1rbG5OZW+rSmOjyfy2x9/+Hz8"
    b"gH0+nrhv67Zv27ZvEUqmC2m8/lpVDILjaitx27j5pY3bP464+4Ij7p4Cz6fdIX4jMUhUYWQlvfARP/Ejtv0jqovwtSAWNNXY"
    b"YSaW5miDFy/UtGUYy4pv2ykzYgueBht6AUgAsMvXBhvu7nL3xTsPqsiaIF15L/xS4lXGNYqIknqNftVumoMQFh3MHGSBO+pF"
    b"tDJn5IuOQXVSkAVmu0E5QQpMyP5SpvuMZg1A0jNHDp6m+3ZgPqg0y4w9kllTsFltSuWen4yoo7T/u03B9IhBbC9QFzmTi7jn"
    b"lLcpjyOack8Aqdn7u31fy04m3lPt7I8QgA5Q/A2WRg0p3qg0i7/JmH+iF5Vtn41ZIX7aRNK0lN1KAwiVMlikHome7kP0/E5E"
    b"zzcSrc1tsU/JUAxWizulKSLdo1nuA3L8gBw/IMcvhBzf6GRczmiAooYb7BWa0zb34K304Rzz4RzzbueYJwLikAV0BYdNeHBM"
    b"90E8y4WFZzGBOfEslzZAvDwWKr5NH2GVH2GVXxZW+UQIoG/RGc5toZAhxA0DSEv8akD4FANIC5VKE+y7WvU//xc+HM0NvLoA"
    b"AA=="
)))

if __name__=="__main__":
    try:main()
    except (Uyari,APIError,BackupFailure) as exc:print(exc);sys.exit(1)
    except KeyboardInterrupt:print("Durduruldu.")
    except Exception as exc:print("Başlatma sorunu:",type(exc).__name__);sys.exit(1)
