# Didafast ShopeePay QRIS Gateway

Gateway self-hosted untuk menggantikan endpoint Adijaya yang sudah tidak
tersedia. Satu service ini dapat dipakai bersama oleh GampilOh, website, dan
bot. QR dibuat lokal, mutasi hanya dibaca, dan SQLite mencegah transaksi/order
diproses ganda setelah restart.

> Penting: akses `partner-web` bersifat tidak resmi dan dapat berubah sewaktu-
> waktu. Gateway ini **read-only** dan tidak memiliki operasi refund, transfer,
> atau penarikan dana. Untuk jaminan jangka panjang gunakan API merchant resmi
> ShopeePay.

## Endpoint kompatibel

Semua endpoint berikut memerlukan header `X-API-Key`:

- `POST /shopeepay-v2/api/auth/login` — mengambil token `B:` dari cookie/JWT.
- `POST /shopeepay-v2/api/qris/generate` — membuat QR dinamis secara lokal.
- `POST /shopeepay-v2/api/mutasi` — membaca mutasi dalam format yang sudah
  dipakai GampilOh, website, dan bot.

API order native juga tersedia di `/docs`: order idempoten, nominal unik,
status, QR PNG, SSE, orphan payment, dan statistik.

## Kompatibilitas checkout

- Kirim `include_static: true` saat membuat QR untuk meminta `static_qr_url`, gambar QR merchant asli tanpa nominal. Tampilkan sebagai pilihan jika ShopeePay menolak QR bernominal. Pelanggan harus memasukkan total persis termasuk kode unik sebelum invoice berakhir. Jangan meminta pelanggan yang sudah bayar mengulangi pembayaran.
- `qr_url` tetap memuat gambar bernominal. `qr_payload` berisi teks yang sama dengan isi gambar. Konversi lokal tidak mendaftarkan invoice ke ShopeePay.
- Untuk mutasi, kirim `start_time` berupa detik Unix saat invoice dibuat. Hasil dapat mencakup transaksi sebelumnya dalam jam yang sama. Selalu cocokkan nominal, waktu dan ID transaksi di backend pemanggil. Gateway membaca halaman berikutnya hingga selesai dan mengembalikan HTTP 502 bila hasil terpotong. Coba lagi tanpa menandai invoice gagal.
- Cache per sesi berlaku 3 detik. Set `MUTATION_CACHE_SECONDS=0` untuk mematikannya. Gunakan `INVOICE_MAX_PAGES=100` dan `LEGACY_MUTATION_MAX_PAGES=100` untuk batas pencarian baru dan lama.
- Isi `TELEGRAM_BOT_TOKEN` dan `TELEGRAM_CHAT_ID` untuk notifikasi penolakan sesi, maksimal sekali per 15 menit per proses. Mode mock tidak mengirim pesan.

## Siapkan konfigurasi

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
nano .env
```

Isi minimal:

```dotenv
SHOPEE_TOKEN=B:...
API_KEY=<hasil acak di atas>
QRIS_STATIC=00020101...
```

- `SHOPEE_TOKEN`: token pada payload request `get-transaction-list`, biasanya
  diawali `B:`. Jangan masukkan cookie penuh ke variabel ini.
- `API_KEY`: rahasia antar-backend. Gunakan nilai sama pada konfigurasi client.
- `QRIS_STATIC`: payload QRIS statis tanpa nominal.

Rahasia tidak boleh di-commit. Endpoint login menerima cookie hanya di body
HTTPS, mengekstrak token di memori, dan tidak menuliskannya ke log/database.

## Jalankan dengan Docker

```bash
docker compose config
docker compose build --pull
docker compose up -d
docker compose ps
curl -fsS http://127.0.0.1:8088/health
```

Port hanya bind ke `127.0.0.1:8088`. Pasang Nginx/Caddy dan TLS bila gateway
akan diakses lewat domain. Jangan expose port container langsung ke internet.

Contoh request internal:

```bash
curl -fsS http://127.0.0.1:8088/shopeepay-v2/api/mutasi \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $SHOPEEPAY_GATEWAY_API_KEY" \
  --data '{"token":"B:..."}'
```

## Uji tanpa akun asli

Jangan gunakan token produksi dalam test. Set sementara `MOCK_MODE=true`, lalu:

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
pytest
```

Kembalikan `MOCK_MODE=false` sebelum produksi.

## Operasional

- Database berada di volume Docker `shopeepay_gateway_data` dan tetap ada saat
  container diganti.
- Jika token ditolak, perbarui `SHOPEE_TOKEN` di `.env` lalu jalankan
  `docker compose up -d --force-recreate`.
- Cookie/JWT bukan refresh token resmi. Endpoint login hanya mengekstrak token
  yang tertanam di cookie; jika sesi merchant benar-benar berakhir, login ulang
  tetap diperlukan.
- Pantau `docker compose logs --tail=200 shopeepay-gateway` dan field `poller`
  pada `/health`.

Lihat [NOTICE.md](NOTICE.md) untuk atribusi dan batasan integrasi. Dokumentasi
upstream disimpan di [UPSTREAM_README.md](UPSTREAM_README.md).
