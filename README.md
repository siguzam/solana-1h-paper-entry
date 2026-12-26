[![Bounty](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c) [![Rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c/siguzam/solana-1h-paper-entry/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c) [![Reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c/siguzam/solana-1h-paper-entry/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c)

# Solana 1H Bar Paper Sprint

Bot paper-trading make.fun untuk template `solana-bars-1h` dan replay bars-forward-72h. Tujuannya menjaga eksposur agar net PnL dapat bersaing dengan baseline buy-and-hold, sambil membatasi risiko dan mempertahankan aktivitas trade.

## Strategi

- Anchor sleeve membeli basket awal dari simbol yang memiliki bar, dengan target 95% equity dan batas lunak 13.5% per simbol. Jika warmup minimal 24 bar dan median return 24 jam di bawah -3%, anchor turun menjadi 60%.
- Setiap 12 bar tradable, ranking memakai 60% return 12 jam, 40% return 24 jam, penalti drawdown dari high 24 jam, dan penalti volatilitas hourly. Enam skor terbaik di atas -0.5% mendapat bobot tangga yang dikalikan tide gate.
- Rotasi menutup posisi di luar target dan hanya menambah posisi dari kas yang tersedia sebelum order pada batch itu.
- Risk exit melindungi posisi yang jatuh dan mengunci sebagian keuntungan setelah retrace dari peak.

## Guardrail

Paper-only, long-only, tanpa leverage dan tanpa jaringan. Brake equity memangkas atau menutup posisi saat drawdown portofolio melewati ambang. Probe SOL membantu mencapai minimal 8 trade; setelah bar tradable ke-70 bot hanya mengirim sell. Semua order dibatasi caps hello.

## Menjalankan

```sh
python3 main.py
```

Kirim stream NDJSON protokol bars-replay ke stdin. Setiap batch memperoleh satu reply NDJSON dan stdout di-flush. `done` mengakhiri proses.

## Protokol dan state

Agent menerima `hello` untuk menyimpan simbol, skala harga/qty/quote, caps, fees, modal, dan `warmup_bars` (default 0). Hello tidak menghasilkan output. Riwayat close disimpan per simbol; keputusan menggunakan hanya close yang sudah datang. Selama warmup, tiap batch tetap dicatat dan dibalas dengan `orders: []`. Batch tradable membalas `reply` dengan `seq` yang sama. Baris kosong dilewati.

Harga dan qty menggunakan integer string pada skala simbol masing-masing. Nilai notional dan cost memakai integer quote units. Order memakai `max_slippage_bps: 100` serta id `b<seq>-<symbol>` atau `s<seq>-<symbol>`. Pesan `done` menghentikan proses tanpa reply.

## Detail guardrail

Stop rugi penuh berlaku pada penurunan 7.5% dari cost dan memulai cooldown simbol 12 bar; pada penurunan 5.5%, skor negatif memicu penjualan separuh. Retrace 7% dari peak close sejak posisi diamati memicu satu penjualan separuh. Brake portofolio memangkas separuh pada drawdown 10% dan menutup semua serta menghentikan pembelian 12 bar pada 16%. Probe 2% equity dijadwalkan pada bar tradable ke-64 bila fills terhitung kurang dari 10, lalu dijual tiga bar kemudian bila masih ada. Satu batch tidak memakai hasil jual untuk mendanai pembelian.

Verifikasi lokal dapat memakai stream hello, batch, dan done sintetis melalui stdin; jumlah baris reply harus sama dengan jumlah batch. Strategi deterministik dan memakai Python standard library saja.

## Bounty

Entri ini untuk paper-trading make.fun, bukan uang nyata: https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c
