# 📝 Yerel AI Not Düzenleyici

Bilgisayarınızdaki `.txt` ve `.md` notlarını **tamamen yerel** bir yapay zeka modeliyle (Ollama) düzenleyen masaüstü uygulaması (Linux, macOS, Windows). Notlarınız hiçbir zaman bilgisayarınızdan çıkmaz.

## Özellikler

- **Klasör tarayıcı:** Klasör yolunu yazın veya (masaüstü modunda) 📂 ile seçin; `.txt` / `.md` dosyaları sol panelde listelenir.
- **Önizleme:** `.txt` ham metin olarak, `.md` ise `marked` + `DOMPurify` + `highlight.js` ile güvenli ve biçimlendirilmiş olarak gösterilir.
- **.txt → .md dönüştürme:** Ollama metni anlamını bozmadan başlık, liste ve vurgularla Markdown'a çevirir ve aynı adla `.md` olarak kaydeder. İşlemden önce orijinal dosya `yedek/` klasörüne kopyalanır.
- **Özet ekleme:** Kelime eşiğini (varsayılan 300) aşan notların başına `> **Özet:**` bloğu eklenir. Uzun notlar Map-Reduce ile (~1500 kelimelik parçalar) özetlenir. Zaten özet varsa onay istenir.
- **Durum takibi:** Ollama kapalıysa veya model yüklü değilse arayüzde uyarı gösterilir; uzun işlemlerde arayüz donmaz, geçen süre görünür.

## Proje yapısı

```
notepad_localai/
├── backend/
│   ├── main.py           # FastAPI uç noktaları
│   ├── file_manager.py   # Güvenli dosya işlemleri (path traversal koruması)
│   ├── ai_service.py     # Ollama istemcisi, promptlar, chunking, map-reduce
│   ├── desktop.py        # pywebview masaüstü penceresi
│   └── requirements.txt
├── frontend/
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts    # Geliştirme modunda /api proxy'si
│   └── src/
│       ├── main.ts       # Arayüz mantığı
│       ├── api.ts        # Backend istemcisi
│       ├── viewer.ts     # Markdown / metin görüntüleyici
│       └── style.css
└── README.md
```

## Desteklenen sistemler

| Sistem | Durum | Pencere arka ucu |
|---|---|---|
| Fedora Linux | Test edildi | GTK + WebKitGTK |
| Diğer Linux dağıtımları | Beklenen: çalışır (paket adları değişir) | GTK + WebKitGTK |
| macOS | Beklenen: çalışır, test edilmedi | WKWebView (ek paket gerekmez) |
| Windows 10/11 | Beklenen: çalışır, test edilmedi | WebView2 (Windows 11'de hazır gelir) |

> macOS ve Windows adımları kod incelemesine dayanır; bu sistemlerde denenmemiştir. Sorun yaşarsanız "Sorun giderme" bölümüne bakın.

## Kurulum

Önce işletim sisteminize uygun bölümü izleyin, ardından "Ortak adımlar"a geçin.

### 1. Sistem bağımlılıkları

**Fedora Linux**

```bash
sudo dnf install -y python3 python3-pip nodejs npm \
    python3-gobject gtk3 webkit2gtk4.1
```

`python3-gobject` ve `webkit2gtk4.1`, pywebview'in GTK penceresi için gereklidir.

**Ubuntu / Debian**

```bash
sudo apt install -y python3 python3-venv python3-pip nodejs npm \
    python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1
```

**macOS** ([Homebrew](https://brew.sh) ile)

```bash
brew install python node
```

**Windows** (PowerShell, [winget](https://learn.microsoft.com/windows/package-manager/) ile)

```powershell
winget install Python.Python.3.12
winget install OpenJS.NodeJS.LTS
```

Windows 10'da [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) yüklü değilse ayrıca kurun. Kurulumdan sonra PowerShell'i kapatıp yeniden açın.

### 2. Ollama

- **Linux:** `curl -fsSL https://ollama.com/install.sh | sh`
- **macOS / Windows:** <https://ollama.com/download> adresinden yükleyiciyi indirin (macOS'ta `brew install ollama` da olur). Uygulama arka planda servis olarak çalışır.

Servisi başlatın ve modeli indirin:

```bash
sudo systemctl enable --now ollama     # yalnızca Linux (veya ayrı terminalde: ollama serve)
ollama pull qwen2.5:7b
```

Kontrol (tüm sistemler):

```bash
ollama list                            # modeller listelenmeli
ollama ps                              # çalışan model ve CPU/GPU kullanımı
```

`curl http://localhost:11434/api/tags` komutu JSON döndürmelidir (Windows PowerShell'de `curl.exe` yazın).

### 3. Python sanal ortamı (backend)

**Linux**

```bash
cd backend
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
pip install -r requirements.txt
```

> `--system-site-packages`, dnf/apt ile kurulan PyGObject paketinin sanal ortamdan görülebilmesi içindir; böylece PyGObject'i pip ile derlemek gerekmez.

**macOS**

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**Windows (PowerShell)**

```powershell
cd backend
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

PowerShell betik çalıştırmayı engellerse bir kez şunu çalıştırın: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. Komut İstemi (cmd) kullanıyorsanız `.venv\Scripts\activate.bat` yazın.

### 4. Frontend (tüm sistemlerde aynı)

```bash
cd frontend
npm install
npm run build        # frontend/dist oluşturulur
```

## Çalıştırma

### Masaüstü uygulaması

Linux / macOS:

```bash
cd backend
source .venv/bin/activate
python desktop.py
```

Windows (PowerShell):

```powershell
cd backend
.venv\Scripts\Activate.ps1
python desktop.py
```

Sunucu `127.0.0.1:8765` adresinde arka planda başlar (port doluysa boş bir port seçilir) ve uygulama penceresi açılır.

### Tarayıcıda / geliştirme modunda

İki terminal açın (sanal ortam etkinken):

```bash
# Terminal 1 – backend
cd backend
uvicorn main:app --reload --port 8765

# Terminal 2 – frontend (anında yenileme)
cd frontend
npm run dev
```

Ardından http://localhost:5173 adresini açın. (Frontend derlendiyse doğrudan http://127.0.0.1:8765 de kullanılabilir.)

## Yapılandırma (ortam değişkenleri)

| Değişken            | Varsayılan                 | Açıklama                                                     |
|---------------------|----------------------------|--------------------------------------------------------------|
| `NOTES_ROOT`        | `~` (ev dizini)            | Uygulamanın erişebileceği kök klasör. Dışına çıkılamaz.      |
| `OLLAMA_URL`        | `http://localhost:11434`   | Ollama adresi                                                |
| `OLLAMA_MODEL`      | `qwen2.5-coder:latest`             | Varsayılan model (arayüzdeki Ayarlar'dan da değiştirilebilir)|
| `OLLAMA_TIMEOUT`    | `120.0`                    | Tek bir model isteği için zaman aşımı (saniye)              |
| `OLLAMA_NUM_CTX`    | `8192`                     | Model bağlam penceresi (token)                               |
| `SUMMARY_THRESHOLD` | `300`                      | Varsayılan özet kelime eşiği                                 |
| `NOTES_PORT`        | `8765`                     | Masaüstü modunda tercih edilen port                          |
| `PYWEBVIEW_GUI`     | otomatik                   | Pencere arka ucunu zorlamak için: `gtk`, `qt` (Linux), `edgechromium`/`mshtml` (Windows), `cocoa` (macOS) |

Ortam değişkeni ayarlama örnekleri:

```bash
# Linux / macOS
NOTES_ROOT=~/Belgeler/notlar OLLAMA_MODEL=llama3.2 OLLAMA_TIMEOUT=300 python desktop.py
```

```powershell
# Windows (PowerShell)
$env:NOTES_ROOT = "D:\Notlar"
$env:OLLAMA_TIMEOUT = "300"
python desktop.py
```

> **Önemli:** `NOTES_ROOT` varsayılan olarak ev dizinidir (Windows'ta `C:\Users\<ad>`). Başka bir sürücüdeki (`D:\` gibi) notlara erişmek için bu değişkeni o klasöre ayarlayın; aksi halde istekler 403 döner.

## API

| Yöntem | Yol                     | Açıklama |
|--------|-------------------------|----------|
| GET    | `/api/health`           | Backend ve Ollama durumu, yüklü modeller |
| GET    | `/api/files?dir=...`    | Klasördeki `.txt` / `.md` dosyaları |
| GET    | `/api/file?path=...`    | Dosya içeriği, kelime sayısı, özet var mı |
| POST   | `/api/convert`          | `{path, model?, overwrite?, remove_original?}` – `.txt` → `.md` |
| POST   | `/api/summarize`        | `{path, model?, threshold?, overwrite?}` – başa özet ekler |

- `409` + `code: "MD_EXISTS"` / `"SUMMARY_EXISTS"`: hedef `.md` ya da özet zaten var; `overwrite: true` ile tekrar gönderin (arayüz bunu onay penceresiyle yapar).
- `503`: Ollama kapalı · `504`: model zaman aşımı · `424`: model yüklü değil · `403`: izin verilen klasör dışı · `423`: dosya başka bir program tarafından kilitli (özellikle Windows).

## Güvenlik

- Tüm yollar `resolve_safe_path()` ile `Path.expanduser().resolve()` + `is_relative_to(NOTES_ROOT)` kontrolünden geçer; `..` veya sembolik bağlantı ile kök dışına çıkış **403** ile engellenir.
- Yalnızca `.txt` ve `.md` uzantılarına izin verilir; okumalarda hedefin normal dosya olduğu doğrulanır. 5 MB üzerindeki dosyalar reddedilir.
- Yedekler (`yedek/`) de `resolve_safe_path` ile doğrulanır; aynı adlı yedek varsa üzerine yazılmaz, zaman damgalı yeni dosya oluşturulur. Özet eklemeden önce de yedek alınır.
- Yazma işlemleri atomiktir (geçici dosya + `os.replace`); AI işlemi sırasında dosya değişirse kayıt yapılmaz. Windows'ta dosya başka bir programda açıksa kayıt birkaç kez yeniden denenir, olmazsa anlaşılır bir hata (423) döner ve orijinal dosya bozulmaz.
- Markdown çıktısı DOMPurify ile temizlenir; sunucu yalnızca `127.0.0.1` üzerinde dinler.

## Sorun giderme

- **"Ollama kapalı" uyarısı:** `systemctl status ollama` ile kontrol edin; `sudo systemctl start ollama` veya `ollama serve`.
- **"Model yok" uyarısı:** `ollama pull qwen2.5:7b` veya Ayarlar'dan yüklü bir model seçin.
- **Windows: "dosya başka bir program tarafından kullanılıyor" (423):** Notu açık tutan programı (Word, Not Defteri, eşzamanlama istemcisi) kapatıp işlemi tekrarlayın. Yedek yine de `yedek/` klasöründedir.
- **Windows: pencere boş açılıyor:** WebView2 Runtime eksik olabilir; yukarıdaki bağlantıdan kurun. Gerekirse `$env:PYWEBVIEW_GUI="edgechromium"` deneyin.
- **macOS: "Python ağ bağlantılarını kabul etsin mi?" sorusu:** Uygulama yalnızca `127.0.0.1` üzerinde dinler; izin verebilirsiniz.
- **504 zaman aşımı:** CPU'da büyük notlar uzun sürebilir. `OLLAMA_TIMEOUT=300` ile süreyi artırın veya daha küçük bir model (`qwen2.5:3b`) kullanın. Uzun metinler zaten parçalara bölünerek işlenir; zaman aşımı parça başınadır.
- **Linux – pencere açılmıyor / `No module named 'gi'`:** `sudo dnf install python3-gobject webkit2gtk4.1` ve sanal ortamı `--system-site-packages` ile yeniden oluşturun. Alternatif olarak Qt arka ucu: `pip install "pywebview[qt]"` ve `PYWEBVIEW_GUI=qt python desktop.py`.
- **`npm install` esbuild uyarısı (npm ≥ 11):** "install scripts not yet covered by allowScripts" uyarısı derlemeyi engellemez; isterseniz `npm install-scripts approve esbuild` ile onaylayabilirsiniz.
- **Küçük modellerde kalite:** 3B ve altı modeller dönüştürmede içerik kaydırabilir; Türkçe için en az 7B önerilir. Her işlemden önce alınan yedek `yedek/` klasöründedir.
