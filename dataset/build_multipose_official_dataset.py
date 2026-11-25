"""Pembangun Dataset Resmi Multi-Pose 3 Sisi Muka (Depan, Samping Kiri, Samping Kanan)
untuk SIMRS Biometric Queue Testbed — Total 950 Foto Resmi Non-AI.

Komposisi Benchmark Resmi (Total = 950 Foto JPEG 640x480):
1. `images/enrolled/` (250 Subjek x 3 Sisi = 750 Foto):
   - MHS-2026-001 s/d MHS-2026-200 (200 orang x 3 sisi = 600 foto):
       FEI Face Database (Centro Universitário FEI, São Paulo, Brazil)
       Sumber resmi: https://fei.edu.br/~cet/facedatabase.html
       Pose: Depan (*-11.jpg), Samping/Serong Kiri (*-03.jpg), Samping/Serong Kanan (*-08.jpg)
   - MHS-2026-201 s/d MHS-2026-232 (32 orang x 3 sisi = 96 foto):
       PICS Iranian Women Face Database (University of Stirling, UK)
       Sumber resmi: https://pics.stir.ac.uk/2D_face_sets.htm
       Pose: Depan (if<N>01.JPG), Serong Kiri Netral, Serong Kanan Netral
   - MHS-2026-233 s/d MHS-2026-247 (15 orang x 3 sisi = 45 foto):
       Pointing'04 Head Pose Image Database (INRIA Rhône-Alpes, Grenoble, France)
       Sumber resmi: http://crowley-coutaz.fr/Head%20Pose%20Image%20Database.html
       Pose: Depan (+0+0), Serong Kiri (+0+30), Serong Kanan (+0-30)
   - MHS-2026-248 s/d MHS-2026-250 (3 orang x 3 sisi = 9 foto):
       CFP — Celebrities in Frontal-Profile (University of Maryland, IEEE WACV 2016)
       Sumber resmi: http://www.cfpw.io/
       Pose: Frontal + Profil Kiri + Profil Kanan (subjek 118, 143, 276)

2. `images/test_positive/` (100 Foto Uji Pasien Asli — 100% Foto Kamera Berbeda, Bukan Editan/AI):
   - 65 subjek FEI (15 Senyum *-12, 15 Frontal Kedua *-13, 15 Serong Kiri *-05,
                    15 Serong Kanan *-06, 5 Pencahayaan Redup Asli *-14)
   - 25 subjek PICS Iranian (25 Senyum Asli if<N>02.JPG)
   - 10 subjek Pointing'04 (10 Sesi Pengambilan Kedua Asli person<N>2*+0+0.jpg)

3. `images/test_negative/` (100 Foto Uji Impostor / Orang Asing Resmi):
   - 60 orang dari PICS Utrecht ECVP Face Database (https://pics.stir.ac.uk/2D_face_sets.htm)
   - 40 orang dari PICS Aberdeen Face Database (https://pics.stir.ac.uk/2D_face_sets.htm)
"""

from __future__ import annotations

import csv
import json
import re
import sqlite3
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
ENROLLED_DIR = BASE_DIR / "images" / "enrolled"
POSITIVE_DIR = BASE_DIR / "images" / "test_positive"
NEGATIVE_DIR = BASE_DIR / "images" / "test_negative"
METADATA_JSON_PATH = BASE_DIR / "metadata.json"
METADATA_CSV_PATH = BASE_DIR / "metadata.csv"
TEST_CASES_PATH = BASE_DIR / "test_cases.json"
MANIFEST_PATH = BASE_DIR / "official_dataset_manifest.json"
CACHE_DIR = Path(tempfile.gettempdir()) / "official_face_datasets"

TARGET_WIDTH = 640
TARGET_HEIGHT = 480
TARGET_BENCHMARK_SUBJECTS = 250
TARGET_POSITIVE_CASES = 100
TARGET_NEGATIVE_CASES = 100

OFFICIAL_SOURCES = {
    "FEI": {
        "name": "FEI Face Database (Centro Universitário FEI, Brazil)",
        "url": "https://fei.edu.br/~cet/facedatabase.html",
        "citation": (
            "Thomaz, C. E., & Giraldi, G. A. (2010). A new ranking method for principal "
            "components analysis and its application to face image analysis. "
            "Image and Vision Computing, 28(6), 902–913."
        ),
    },
    "PICS_IRANIAN": {
        "name": "PICS — Iranian Women Face Database (University of Stirling, UK)",
        "url": "https://pics.stir.ac.uk/2D_face_sets.htm",
        "citation": (
            "Psychological Image Collection at Stirling (PICS) — Iranian Women Face Set, "
            "University of Stirling, United Kingdom."
        ),
    },
    "POINTING04": {
        "name": "Pointing'04 Head Pose Image Database (INRIA Grenoble, France)",
        "url": "http://crowley-coutaz.fr/Head%20Pose%20Image%20Database.html",
        "citation": (
            "Gourier, N., Hall, D., & Crowley, J. L. (2004). Estimating Face Orientation "
            "from Robust Detection of Salient Facial Features. ICPR International Workshop "
            "on Visual Observation of Deictic Gestures (Pointing'04)."
        ),
    },
    "CFP": {
        "name": "CFP — Celebrities in Frontal-Profile Dataset (University of Maryland, WACV 2016)",
        "url": "http://www.cfpw.io/",
        "citation": (
            "Sengupta, S., Chen, J.-C., Castillo, C., Patel, V. M., Chellappa, R., & Jacobs, D. W. "
            "(2016). Frontal to Profile Face Verification in the Wild. IEEE WACV 2016."
        ),
    },
    "PICS_UTRECHT": {
        "name": "PICS — Utrecht ECVP Face Database (University of Stirling, UK)",
        "url": "https://pics.stir.ac.uk/2D_face_sets.htm",
        "citation": (
            "Psychological Image Collection at Stirling (PICS) — Utrecht ECVP Face Set (2008), "
            "University of Stirling, United Kingdom."
        ),
    },
    "PICS_ABERDEEN": {
        "name": "PICS — Aberdeen Face Database (University of Stirling, UK)",
        "url": "https://pics.stir.ac.uk/2D_face_sets.htm",
        "citation": (
            "Psychological Image Collection at Stirling (PICS) — Ian Craw Aberdeen Face Set, "
            "University of Stirling, United Kingdom."
        ),
    },
}

ARCHIVE_URLS = {
    "fei_part1.zip": "https://fei.edu.br/~cet/originalimages_part1.zip",
    "fei_part2.zip": "https://fei.edu.br/~cet/originalimages_part2.zip",
    "fei_part3.zip": "https://fei.edu.br/~cet/originalimages_part3.zip",
    "fei_part4.zip": "https://fei.edu.br/~cet/originalimages_part4.zip",
    "pics_iranian.zip": "https://pics.stir.ac.uk/zips/Iranian.zip",
    "HeadPoseImageDatabase.tar.gz": "http://crowley-coutaz.fr/HeadPoseDataSet/HeadPoseImageDatabase.tar.gz",
    "cfp-dataset.zip": "http://www.cfpw.io/cfp-dataset.zip",
    "pics_utrecht.zip": "https://pics.stir.ac.uk/zips/utrecht.zip",
    "pics_aberdeen.zip": "https://pics.stir.ac.uk/zips/Aberdeen.zip",
}

# Daftar ID subjek perempuan FEI hasil audit visual langsung (100 perempuan, 100 laki-laki)
FEI_FEMALE_IDS: set[int] = {
    11, 12, 15, 21, 25, 26, 28, 29, 37, 39, 43, 51, 58, 60, 62, 69, 72, 75, 78, 79,
    84, 85, 86, 87, 91, 96, 97, 98, 99, 100, 101, 102, 103, 104, 105, 106, 117, 119,
    121, 122, 123, 124, 125, 126, 127, 128, 129, 130, 131, 132, 133, 134, 135, 136,
    137, 138, 139, 140, 141, 142, 143, 144, 145, 146, 149, 150, 151, 155, 156, 157,
    158, 159, 160, 161, 162, 163, 164, 166, 167, 168, 170, 172, 173, 174, 175, 176,
    177, 178, 179, 180, 181, 183, 184, 189, 195, 196, 197, 198, 199, 200,
}

# Gender Pointing'04 hasil audit visual langsung (P02 & P03 perempuan, sisanya laki-laki)
POINTING04_FEMALE_IDS: set[int] = {2, 3}
# 10 subjek Pointing'04 dengan sesi ke-2 paling bersih (mengecualikan P02 yg overexposed)
POINTING04_TEST_IDS: set[int] = {1, 3, 4, 6, 7, 8, 9, 11, 13, 15}

# 3 subjek CFP-FP pilihan bersih tanpa watermark (hasil audit visual langsung)
CFP_SELECTED: list[dict[str, str]] = [
    {
        "sid": "118",
        "gender": "L",
        "front": "cfp-dataset/Data/Images/118/frontal/09.jpg",
        "left": "cfp-dataset/Data/Images/118/profile/02.jpg",
        "right": "cfp-dataset/Data/Images/118/profile/04.jpg",
    },
    {
        "sid": "143",
        "gender": "P",
        "front": "cfp-dataset/Data/Images/143/frontal/02.jpg",
        "left": "cfp-dataset/Data/Images/143/profile/02.jpg",
        "right": "cfp-dataset/Data/Images/143/profile/03.jpg",
    },
    {
        "sid": "276",
        "gender": "P",
        "front": "cfp-dataset/Data/Images/276/frontal/03.jpg",
        "left": "cfp-dataset/Data/Images/276/profile/01.jpg",
        "right": "cfp-dataset/Data/Images/276/profile/02.jpg",
    },
]

POLIKLINIK_DOCTORS: list[tuple[str, str]] = [
    ("Poli Umum", "dr. Sinta Maharani"),
    ("Poli Penyakit Dalam", "dr. Hendra Wijaya, Sp.PD"),
    ("Poli Jantung", "dr. Bambang Hartono, Sp.JP"),
    ("Poli Paru & Pernapasan", "dr. Faisal Rahman, Sp.P"),
    ("Poli Saraf (Neurologi)", "dr. Arifin Putra, Sp.N"),
    ("Poli Mata", "dr. Ratna Kusuma, Sp.M"),
    ("Poli Gigi & Mulut", "drg. Nadia Larasati"),
    ("Poli THT", "dr. Lukman Hakim, Sp.THT-KL"),
    ("Poli Kulit & Kelamin", "dr. Clara Wijaya, Sp.KK"),
    ("Poli Ortopedi", "dr. Kevin Santoso, Sp.OT"),
]

MALE_FIRST_NAMES = [
    "Agus", "Ahmad", "Akbar", "Alif", "Andi", "Angga", "Arief", "Arjuna", "Bagus", "Bayu",
    "Bima", "Budi", "Cahyo", "Daffa", "Danang", "Dedi", "Denny", "Dharma", "Dicky", "Dwi",
    "Eko", "Eri", "Fadli", "Fahmi", "Faizal", "Farhan", "Fauzan", "Feri", "Fikri", "Galih",
    "Gilang", "Guntur", "Hadi", "Hafiz", "Hamdani", "Hanif", "Hari", "Haris", "Hasan", "Heri",
    "Hidayat", "Ibrahim", "Ichsan", "Idris", "Ihsan", "Imam", "Indra", "Irfan", "Irwan", "Ismail",
    "Ivan", "Jaka", "Joko", "Kamil", "Kemal", "Kurnia", "Lutfi", "Mahendra", "Malik", "Maulana",
    "Miftah", "Muhammad", "Nanda", "Naufal", "Nugraha", "Nur", "Oki", "Pandu", "Panji", "Prasetyo",
    "Putra", "Rafi", "Rahmat", "Raka", "Rama", "Randi", "Rangga", "Rayhan", "Rendy", "Revan",
    "Reynaldi", "Ridho", "Ridwan", "Rifki", "Rizal", "Rizki", "Robby", "Rudi", "Ryan", "Salman",
    "Samsul", "Sandi", "Satria", "Setiawan", "Sigit", "Slamet", "Surya", "Syahrul", "Taufik", "Teguh",
    "Tri", "Wahyu", "Wawan", "Widodo", "Wijaya", "Wildan", "Wisnu", "Yanto", "Yogi", "Yudha",
    "Yusuf", "Zaki", "Zulfikar",
]

MALE_LAST_NAMES = [
    "Pratama", "Saputra", "Wijaya", "Santoso", "Kusuma", "Nugroho", "Hidayat", "Ramadhan",
    "Setiawan", "Permana", "Firmansyah", "Kurniawan", "Putra", "Mahendra", "Wibowo", "Susanto",
    "Gunawan", "Hakim", "Fauzi", "Purnama", "Suryadi", "Prabowo", "Utomo", "Yulianto",
    "Hardiansyah", "Syahputra", "Alamsyah", "Hermawan", "Riyadi", "Budiman", "Mulyadi", "Nasution",
]

FEMALE_FIRST_NAMES = [
    "Adelia", "Aisyah", "Alisa", "Amalia", "Amanda", "Amelia", "Ananda", "Andini", "Anggi", "Anggun",
    "Anindya", "Anisa", "Annisa", "Arini", "Astri", "Astrid", "Ayu", "Aziza", "Bella", "Bunga",
    "Cahya", "Cantika", "Chandra", "Cindy", "Citra", "Clara", "Dara", "Desi", "Desita", "Devi",
    "Devina", "Dewi", "Diah", "Dian", "Diana", "Dina", "Dinda", "Dini", "Dita", "Eka",
    "Elisa", "Elsa", "Endah", "Erika", "Erna", "Esti", "Eva", "Fadilla", "Farah", "Fatimah",
    "Febri", "Fina", "Fitri", "Fitria", "Gita", "Hana", "Hani", "Hanifah", "Hesti", "Hilda",
    "Ika", "Indah", "Indri", "Ines", "Intan", "Ira", "Irma", "Isna", "Karina", "Kartika",
    "Kayla", "Khansa", "Kiki", "Kirana", "Laila", "Laras", "Lestari", "Lia", "Lina", "Linda",
    "Lutfia", "Maharani", "Mawar", "Maya", "Mega", "Meilani", "Melati", "Melisa", "Mila", "Mira",
    "Mutiara", "Nabila", "Nadia", "Nadira", "Naila", "Nanda", "Nia", "Niken", "Nila", "Nina",
    "Nisa", "Novita", "Nurul", "Okta", "Olivia", "Permata", "Pratiwi", "Puji", "Puspita", "Putri",
    "Rahma", "Rahmawati", "Rani", "Rania", "Ratih", "Ratna", "Regina", "Reni", "Resa", "Resti",
    "Retno", "Ria", "Rika", "Rina", "Rini", "Riska", "Risma", "Risti", "Rizka", "Rosa",
    "Rosita", "Safira", "Safitri", "Salsa", "Salsabila", "Santi", "Sari", "Sekar", "Selvi", "Septi",
    "Shinta", "Silvi", "Sinta", "Siska", "Siti", "Sofia", "Sri", "Suci", "Syifa", "Tania",
]

FEMALE_LAST_NAMES = [
    "Putri", "Sari", "Lestari", "Rahmawati", "Maharani", "Kusuma", "Permatasari", "Anggraini",
    "Handayani", "Wulandari", "Pratiwi", "Puspitasari", "Safitri", "Fitriani", "Oktaviani", "Azzahra",
    "Ningsih", "Utami", "Cahyani", "Kartika", "Melati", "Dewi", "Kurniawati", "Susanti",
    "Wahyuni", "Astuti", "Setiawati", "Purnamasari", "Novitasari", "Damayanti", "Yuliani", "Ramadhani",
]


def _ensure_archive(filename: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    dest = CACHE_DIR / filename
    if dest.exists() and dest.stat().st_size > 1_000_000:
        return dest
    url = ARCHIVE_URLS[filename]
    print(f"[DOWNLOAD] {filename} dari {url} ...", flush=True)
    tmp = dest.with_suffix(".part")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=300) as resp, open(tmp, "wb") as out:
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            out.write(chunk)
    tmp.replace(dest)
    return dest


def _fit_to_640x480(img: np.ndarray) -> np.ndarray:
    """Menyesuaikan citra asli ke 640x480 (rasio 4:3) secara proporsional tanpa mengubah wajah.

    - Jika sudah 640x480 (FEI): dikembalikan apa adanya tanpa modifikasi piksel.
    - Jika rasio ~4:3 (PICS Iranian 1200x900, Pointing'04 384x288): resize proporsional murni.
    - Jika potret / persegi (Utrecht, Aberdeen, CFP): fit tinggi ke 480 lalu pad samping
      menggunakan tepi latar belakang asli (BORDER_REPLICATE) agar proporsi kepala sama
      seperti tangkapan kamera kiosk 640x480.
    """
    h, w = img.shape[:2]
    if w == TARGET_WIDTH and h == TARGET_HEIGHT:
        return img

    aspect = w / float(h)
    target_aspect = TARGET_WIDTH / float(TARGET_HEIGHT)

    if abs(aspect - target_aspect) < 0.08:
        interp = cv2.INTER_AREA if w > TARGET_WIDTH else cv2.INTER_CUBIC
        return cv2.resize(img, (TARGET_WIDTH, TARGET_HEIGHT), interpolation=interp)

    if aspect < target_aspect:
        # Potret / persegi: skalakan tinggi ke TARGET_HEIGHT lalu pad samping dengan
        # warna solid median sudut atas agar tidak ada artefak garis/stretching.
        new_h = TARGET_HEIGHT
        new_w = max(1, int(round(w * (new_h / float(h)))))
        interp = cv2.INTER_AREA if h > new_h else cv2.INTER_CUBIC
        resized = cv2.resize(img, (new_w, new_h), interpolation=interp)
        # Sampel warna latar belakang dari sudut kiri-atas & kanan-atas
        tl = resized[0:12, 0:12].reshape(-1, 3)
        tr = resized[0:12, max(0, new_w - 12) : new_w].reshape(-1, 3)
        corners = np.vstack([tl, tr])
        # Gunakan warna median sudut jika seragam (latar studio), atau abu-abu netral lembut
        if float(np.std(corners)) < 35.0:
            bg = tuple(int(round(x)) for x in np.median(corners, axis=0))
        else:
            bg = (228, 228, 228)
        pad_total = TARGET_WIDTH - new_w
        pad_left = pad_total // 2
        pad_right = pad_total - pad_left
        return cv2.copyMakeBorder(
            resized, 0, 0, pad_left, pad_right, borderType=cv2.BORDER_CONSTANT, value=bg
        )

    # Lebih lebar dari 4:3: crop simetris sisi kiri/kanan lalu resize
    crop_w = int(round(h * target_aspect))
    x0 = max(0, (w - crop_w) // 2)
    cropped = img[:, x0 : x0 + crop_w]
    interp = cv2.INTER_AREA if crop_w > TARGET_WIDTH else cv2.INTER_CUBIC
    return cv2.resize(cropped, (TARGET_WIDTH, TARGET_HEIGHT), interpolation=interp)


def _decode_img(raw: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Gagal mendekode gambar JPEG.")
    return img


def _save_jpeg(path: Path, img: np.ndarray, quality: int = 88) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ok = cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError(f"Gagal menyimpan file JPEG ke {path}")


def _build_unique_indonesian_name(
    gender: str, used: set[str], rng: np.random.Generator
) -> str:
    firsts = MALE_FIRST_NAMES if gender == "L" else FEMALE_FIRST_NAMES
    lasts = MALE_LAST_NAMES if gender == "L" else FEMALE_LAST_NAMES
    for _ in range(500):
        cand = f"{firsts[int(rng.integers(0, len(firsts)))]} {lasts[int(rng.integers(0, len(lasts)))]}"
        if cand not in used:
            used.add(cand)
            return cand
    raise RuntimeError("Tidak dapat menghasilkan nama unik.")


def _generate_nik(idx: int, gender: str, age: int, rng: np.random.Generator) -> str:
    birth_year = max(1955, min(2006, 2026 - age))
    birth_month = int(rng.integers(1, 13))
    birth_day = int(rng.integers(1, 29))
    if gender == "P":
        birth_day += 40
    return f"3273{(idx % 28) + 1:02d}{birth_day:02d}{birth_month:02d}{birth_year % 100:02d}{idx:04d}"


def _clean_previous_benchmark_files() -> None:
    """Membersihkan berkas benchmark lama (MHS-2026-*, UNREG-*) tanpa menyentuh
    foto pendaftaran webcam pribadi pengguna (RM-2026-501B, dll.)."""
    ENROLLED_DIR.mkdir(parents=True, exist_ok=True)
    POSITIVE_DIR.mkdir(parents=True, exist_ok=True)
    NEGATIVE_DIR.mkdir(parents=True, exist_ok=True)

    for p in ENROLLED_DIR.glob("MHS-2026-*.jpg"):
        p.unlink(missing_ok=True)
    for p in POSITIVE_DIR.glob("*.jpg"):
        p.unlink(missing_ok=True)
    for p in NEGATIVE_DIR.glob("*.jpg"):
        p.unlink(missing_ok=True)


def _load_fei_pool() -> dict[int, dict[int, tuple[str, bytes]]]:
    pool: dict[int, dict[int, tuple[str, bytes]]] = defaultdict(dict)
    for part in range(1, 5):
        zpath = _ensure_archive(f"fei_part{part}.zip")
        with zipfile.ZipFile(zpath) as z:
            for name in z.namelist():
                m = re.match(r"(\d+)-(\d+)\.jpg$", name, re.I)
                if not m:
                    continue
                sid, pose = int(m.group(1)), int(m.group(2))
                if pose in (3, 5, 6, 8, 11, 12, 13, 14):
                    pool[sid][pose] = (f"originalimages_part{part}.zip/{name}", z.read(name))
    if len(pool) != 200:
        raise RuntimeError(f"FEI diharapkan 200 subjek, ditemukan {len(pool)}.")
    return pool


def _load_pics_iranian_pool() -> list[dict[str, Any]]:
    zpath = _ensure_archive("pics_iranian.zip")
    by_subj: dict[int, list[tuple[int, str]]] = defaultdict(list)
    with zipfile.ZipFile(zpath) as z:
        for name in sorted(z.namelist()):
            m = re.match(r"if(\d+)(\d{2})\.jpg$", name, re.I)
            if m:
                by_subj[int(m.group(1))].append((int(m.group(2)), name))

        records: list[dict[str, Any]] = []
        for sid in range(1, 33):  # S01..S32 (semua lengkap 5 sudut hasil audit visual)
            items = sorted(by_subj[sid])
            front_name = items[0][1]
            smile_name = items[1][1]
            # Khusus S16 urutan L/R terbalik pada arsip asli (terverifikasi audit visual)
            if sid == 16:
                left_name = items[-4][1]
                right_name = items[-2][1]
            else:
                left_name = items[-2][1]
                right_name = items[-4][1]
            records.append(
                {
                    "orig_id": f"IF-{sid:02d}",
                    "gender": "P",
                    "front": (f"Iranian.zip/{front_name}", z.read(front_name)),
                    "left": (f"Iranian.zip/{left_name}", z.read(left_name)),
                    "right": (f"Iranian.zip/{right_name}", z.read(right_name)),
                    "test_pos": (f"Iranian.zip/{smile_name}", z.read(smile_name)),
                    "test_scenario": "SMILE_EXPRESSION",
                }
            )
    return records


def _load_pointing04_pool() -> list[dict[str, Any]]:
    tpath = _ensure_archive("HeadPoseImageDatabase.tar.gz")
    records: list[dict[str, Any]] = []
    with tarfile.open(tpath, "r:gz") as tf:
        members = {m.name: m for m in tf.getmembers() if m.name.lower().endswith(".jpg")}
        for pid in range(1, 16):  # Person01..Person15
            folder = f"Person{pid:02d}/"
            pfiles = sorted([n for n in members if n.startswith(folder)])

            def _pick(pref: str, suf: str) -> tuple[str, bytes]:
                m = [n for n in pfiles if pref in n and n.endswith(suf)]
                if not m:
                    raise RuntimeError(f"Pointing'04 file hilang: {folder}{pref}*{suf}")
                f = tf.extractfile(members[m[0]])
                assert f is not None
                return (f"HeadPoseImageDatabase.tar.gz/{m[0]}", f.read())

            front = _pick(f"person{pid:02d}1", "+0+0.jpg")
            left = _pick(f"person{pid:02d}1", "+0+30.jpg")
            right = _pick(f"person{pid:02d}1", "+0-30.jpg")
            test_pos = _pick(f"person{pid:02d}2", "+0+0.jpg") if pid in POINTING04_TEST_IDS else None

            records.append(
                {
                    "orig_id": f"Person{pid:02d}",
                    "gender": "P" if pid in POINTING04_FEMALE_IDS else "L",
                    "front": front,
                    "left": left,
                    "right": right,
                    "test_pos": test_pos,
                    "test_scenario": "CROSS_SESSION",
                }
            )
    return records


def _load_cfp_selected() -> list[dict[str, Any]]:
    zpath = _ensure_archive("cfp-dataset.zip")
    records: list[dict[str, Any]] = []
    with zipfile.ZipFile(zpath) as z:
        for item in CFP_SELECTED:
            records.append(
                {
                    "orig_id": f"CFP-{item['sid']}",
                    "gender": item["gender"],
                    "front": (f"cfp-dataset.zip/{item['front']}", z.read(item["front"])),
                    "left": (f"cfp-dataset.zip/{item['left']}", z.read(item["left"])),
                    "right": (f"cfp-dataset.zip/{item['right']}", z.read(item["right"])),
                    "test_pos": None,
                    "test_scenario": None,
                }
            )
    return records


def _load_impostor_pool() -> list[dict[str, Any]]:
    """Memuat 100 orang asing resmi: 60 dari PICS Utrecht ECVP + 40 dari PICS Aberdeen."""
    impostors: list[dict[str, Any]] = []

    # 1. 60 orang unik dari PICS Utrecht ECVP (https://pics.stir.ac.uk/zips/utrecht.zip)
    uzip = _ensure_archive("pics_utrecht.zip")
    with zipfile.ZipFile(uzip) as z:
        by_id: dict[str, list[str]] = defaultdict(list)
        for n in sorted(z.namelist()):
            if not n.lower().endswith(".jpg"):
                continue
            m = re.match(r"([fm]\d+)", n, re.I)
            if m:
                by_id[m.group(1).lower()].append(n)
        for sid in sorted(by_id)[:60]:
            # Pilih foto netral (tanpa akhiran 's.jpg' jika tersedia)
            files = sorted(by_id[sid])
            neutral = [f for f in files if not f.lower().endswith("s.jpg")]
            chosen = neutral[0] if neutral else files[0]
            impostors.append(
                {
                    "source_key": "PICS_UTRECHT",
                    "orig_id": sid,
                    "orig_file": f"utrecht.zip/{chosen}",
                    "gender": "P" if sid.startswith("f") else "L",
                    "raw": z.read(chosen),
                }
            )

    # 2. 40 orang unik dari PICS Aberdeen (https://pics.stir.ac.uk/zips/Aberdeen.zip)
    azip = _ensure_archive("pics_aberdeen.zip")
    with zipfile.ZipFile(azip) as z:
        by_name: dict[str, list[str]] = defaultdict(list)
        for n in sorted(z.namelist()):
            if not n.lower().endswith(".jpg"):
                continue
            # Hindari foto sudut '!' untuk impostor frontal standar
            if "!" in n:
                continue
            m = re.match(r"([a-zA-Z]+)", n)
            if m:
                by_name[m.group(1).lower()].append(n)
        for sname in sorted(by_name)[:40]:
            files = sorted(by_name[sname])
            # Pilih nomor pertama (mis. 'name1.jpg')
            pref = [f for f in files if re.match(rf"^{re.escape(sname)}1\.jpg$", f, re.I)]
            chosen = pref[0] if pref else files[0]
            impostors.append(
                {
                    "source_key": "PICS_ABERDEEN",
                    "orig_id": sname,
                    "orig_file": f"Aberdeen.zip/{chosen}",
                    "gender": "Unknown",
                    "raw": z.read(chosen),
                }
            )

    if len(impostors) != TARGET_NEGATIVE_CASES:
        raise RuntimeError(f"Impostor diharapkan 100, didapat {len(impostors)}.")
    return impostors


def _fei_test_spec(fei_id: int) -> tuple[int, str] | None:
    """Memilih tepat 65 subjek FEI (ID 1..65) untuk 100 sampel test_positive asli."""
    if 1 <= fei_id <= 15:
        return (12, "SMILE_EXPRESSION")   # Foto kamera asli ekspresi tersenyum
    if 16 <= fei_id <= 30:
        return (13, "SECOND_CAPTURE")     # Foto frontal kedua asli
    if 31 <= fei_id <= 45:
        return (5, "SLIGHT_LEFT_YAW")     # Foto asli serong kiri ~15 deg
    if 46 <= fei_id <= 60:
        return (6, "SLIGHT_RIGHT_YAW")    # Foto asli serong kanan ~15 deg
    if 61 <= fei_id <= 65:
        return (14, "LOW_LIGHT_STUDIO")   # Foto asli pencahayaan redup studio
    return None


def main() -> None:
    print("=== MEMBANGUN DATASET RESMI MULTI-POSE 3 SISI (950 FOTO) ===", flush=True)

    # Pertahankan subjek kustom/webcam pribadi pengguna dari metadata.json lama
    custom_subjects: list[dict[str, Any]] = []
    used_names: set[str] = set()
    if METADATA_JSON_PATH.exists():
        old_meta = json.loads(METADATA_JSON_PATH.read_text(encoding="utf-8"))
        for s in old_meta.get("subjects", []):
            pid = str(s.get("person_id", ""))
            if not pid.startswith("MHS-2026-"):
                custom_subjects.append(s)
                if s.get("full_name"):
                    used_names.add(str(s["full_name"]))

    # Bersihkan file benchmark lama (MHS-2026-*, test_positive/*, test_negative/*)
    _clean_previous_benchmark_files()

    fei_pool = _load_fei_pool()
    iranian_pool = _load_pics_iranian_pool()
    pointing_pool = _load_pointing04_pool()
    cfp_pool = _load_cfp_selected()
    impostor_pool = _load_impostor_pool()

    rng = np.random.default_rng(20261125)

    # Susun daftar tepat 250 subjek benchmark multi-pose 3 sisi
    raw_subjects: list[dict[str, Any]] = []

    # 1. 200 Subjek FEI Face Database
    for fei_id in range(1, 201):
        poses = fei_pool[fei_id]
        tspec = _fei_test_spec(fei_id)
        raw_subjects.append(
            {
                "source_key": "FEI",
                "orig_id": f"FEI-{fei_id:03d}",
                "gender": "P" if fei_id in FEI_FEMALE_IDS else "L",
                "age": int(rng.integers(20, 42)),
                "front": poses[11],
                "left": poses[3],
                "right": poses[8],
                "test_pos": poses[tspec[0]] if tspec else None,
                "test_scenario": tspec[1] if tspec else None,
            }
        )

    # 2. 32 Subjek PICS Iranian Women (25 pertama dipakai untuk test_positive)
    for i, rec in enumerate(iranian_pool):
        raw_subjects.append(
            {
                "source_key": "PICS_IRANIAN",
                "orig_id": rec["orig_id"],
                "gender": "P",
                "age": int(rng.integers(22, 56)),
                "front": rec["front"],
                "left": rec["left"],
                "right": rec["right"],
                "test_pos": rec["test_pos"] if i < 25 else None,
                "test_scenario": rec["test_scenario"] if i < 25 else None,
            }
        )

    # 3. 15 Subjek Pointing'04 (10 subjek terpilih dipakai untuk test_positive)
    for rec in pointing_pool:
        raw_subjects.append(
            {
                "source_key": "POINTING04",
                "orig_id": rec["orig_id"],
                "gender": rec["gender"],
                "age": int(rng.integers(21, 45)),
                "front": rec["front"],
                "left": rec["left"],
                "right": rec["right"],
                "test_pos": rec["test_pos"],
                "test_scenario": rec["test_scenario"] if rec["test_pos"] else None,
            }
        )

    # 4. 3 Subjek CFP-FP
    for rec in cfp_pool:
        raw_subjects.append(
            {
                "source_key": "CFP",
                "orig_id": rec["orig_id"],
                "gender": rec["gender"],
                "age": int(rng.integers(26, 48)),
                "front": rec["front"],
                "left": rec["left"],
                "right": rec["right"],
                "test_pos": None,
                "test_scenario": None,
            }
        )

    assert len(raw_subjects) == TARGET_BENCHMARK_SUBJECTS, (
        f"Jumlah subjek harus 250, didapat {len(raw_subjects)}"
    )

    benchmark_subjects: list[dict[str, Any]] = []
    test_cases: list[dict[str, Any]] = []
    manifest_records: list[dict[str, Any]] = []

    pos_counter = 0
    enrolled_photo_count = 0

    for idx, item in enumerate(raw_subjects, start=1):
        person_id = f"MHS-2026-{idx:03d}"
        no_rm = f"RM-2026-{idx:04d}"
        gender = item["gender"]
        gender_label = "Laki-laki" if gender == "L" else "Perempuan"
        age = int(item["age"])
        full_name = _build_unique_indonesian_name(gender, used_names, rng)
        nik = _generate_nik(idx, gender, age, rng)
        poli_name, dokter_name = POLIKLINIK_DOCTORS[(idx - 1) % len(POLIKLINIK_DOCTORS)]
        src_info = OFFICIAL_SOURCES[item["source_key"]]

        front_rel = f"images/enrolled/{person_id}.jpg"
        left_rel = f"images/enrolled/{person_id}__pose2.jpg"
        right_rel = f"images/enrolled/{person_id}__pose3.jpg"

        _save_jpeg(BASE_DIR / front_rel, _fit_to_640x480(_decode_img(item["front"][1])))
        _save_jpeg(BASE_DIR / left_rel, _fit_to_640x480(_decode_img(item["left"][1])))
        _save_jpeg(BASE_DIR / right_rel, _fit_to_640x480(_decode_img(item["right"][1])))
        enrolled_photo_count += 3

        pos_rel: str | None = None
        if item["test_pos"] is not None:
            pos_counter += 1
            pos_rel = f"images/test_positive/{person_id}_query.jpg"
            _save_jpeg(BASE_DIR / pos_rel, _fit_to_640x480(_decode_img(item["test_pos"][1])))
            test_cases.append(
                {
                    "case_id": f"TC-POS-{pos_counter:03d}",
                    "type": "POSITIVE",
                    "scenario": item["test_scenario"],
                    "dataset_source": src_info["name"],
                    "source_file": item["test_pos"][0],
                    "expected_recognized": True,
                    "expected_person_id": person_id,
                    "full_name": full_name,
                    "image_path": pos_rel,
                }
            )

        subj_record = {
            "person_id": person_id,
            "canonical_person_id": person_id,
            "no_rm": no_rm,
            "rm_number": no_rm,
            "nim": no_rm,
            "nik": nik,
            "full_name": full_name,
            "gender": gender,
            "gender_label": gender_label,
            "age": age,
            "poliklinik": poli_name,
            "default_poli": poli_name,
            "dokter": dokter_name,
            "dataset_source": src_info["name"],
            "source_url": src_info["url"],
            "source_subject_id": item["orig_id"],
            "enrolled_poses_count": 3,
            "enrolled_image": front_rel,
            "enrolled_image_left": left_rel,
            "enrolled_image_right": right_rel,
            "enrolled_images": [front_rel, left_rel, right_rel],
            "positive_test_image": pos_rel or "",
            "linked_face_ids": [person_id, f"{person_id}__pose2", f"{person_id}__pose3"],
        }
        benchmark_subjects.append(subj_record)

        manifest_records.append(
            {
                "id": person_id,
                "group": "enrolled_3pose",
                "source_key": item["source_key"],
                "source_name": src_info["name"],
                "source_url": src_info["url"],
                "orig_subject_id": item["orig_id"],
                "files": {
                    "front": {"dest": front_rel, "orig": item["front"][0]},
                    "left": {"dest": left_rel, "orig": item["left"][0]},
                    "right": {"dest": right_rel, "orig": item["right"][0]},
                    "test_positive": (
                        {"dest": pos_rel, "orig": item["test_pos"][0], "scenario": item["test_scenario"]}
                        if pos_rel and item["test_pos"]
                        else None
                    ),
                },
            }
        )

    assert enrolled_photo_count == 750, f"Enrolled harus 750 foto, didapat {enrolled_photo_count}"
    assert pos_counter == TARGET_POSITIVE_CASES, f"Test positive harus 100, didapat {pos_counter}"

    # Tulis 100 foto test_negative (Impostor Resmi: 60 PICS Utrecht + 40 PICS Aberdeen)
    for idx, imp in enumerate(impostor_pool, start=1):
        test_id = f"UNREG-{idx:03d}"
        neg_rel = f"images/test_negative/{test_id}.jpg"
        _save_jpeg(BASE_DIR / neg_rel, _fit_to_640x480(_decode_img(imp["raw"])))
        src_info = OFFICIAL_SOURCES[imp["source_key"]]
        test_cases.append(
            {
                "case_id": f"TC-NEG-{idx:03d}",
                "type": "NEGATIVE",
                "scenario": "IMPOSTOR_UNREGISTERED",
                "dataset_source": src_info["name"],
                "source_file": imp["orig_file"],
                "expected_recognized": False,
                "expected_person_id": None,
                "full_name": f"Pasien Belum Terdaftar {idx}",
                "image_path": neg_rel,
            }
        )
        manifest_records.append(
            {
                "id": test_id,
                "group": "test_negative_impostor",
                "source_key": imp["source_key"],
                "source_name": src_info["name"],
                "source_url": src_info["url"],
                "orig_subject_id": imp["orig_id"],
                "files": {"test_negative": {"dest": neg_rel, "orig": imp["orig_file"]}},
            }
        )

    all_subjects = benchmark_subjects + custom_subjects

    citation_summary = (
        "Multi-Pose Official Academic Benchmark (950 Real Photos): "
        "FEI Face Database (Thomaz & Giraldi, 2010; 200 subjects x 3 poses), "
        "PICS Iranian Women & Utrecht/Aberdeen Sets (University of Stirling, UK), "
        "Pointing'04 Head Pose Database (Gourier et al., INRIA 2004; 15 subjects x 3 poses), "
        "and CFP-FP (Sengupta et al., IEEE WACV 2016; 3 subjects x 3 poses)."
    )

    metadata_payload = {
        "collection_id_default": "attendance-faces",
        "match_threshold_default": 80.0,
        "dataset_citation": citation_summary,
        "official_sources": OFFICIAL_SOURCES,
        "benchmark_summary": {
            "benchmark_subjects": TARGET_BENCHMARK_SUBJECTS,
            "poses_per_subject": 3,
            "enrolled_benchmark_photos": enrolled_photo_count,
            "test_positive_photos": pos_counter,
            "test_negative_photos": TARGET_NEGATIVE_CASES,
            "total_benchmark_photos": enrolled_photo_count + pos_counter + TARGET_NEGATIVE_CASES,
        },
        "total_enrolled": len(all_subjects),
        "benchmark_enrolled_subjects": TARGET_BENCHMARK_SUBJECTS,
        "custom_enrolled_subjects": len(custom_subjects),
        "subjects": all_subjects,
    }
    METADATA_JSON_PATH.write_text(
        json.dumps(metadata_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    csv_fields = [
        "person_id",
        "canonical_person_id",
        "no_rm",
        "nik",
        "full_name",
        "gender",
        "age",
        "poliklinik",
        "dokter",
        "dataset_source",
        "source_url",
        "source_subject_id",
        "enrolled_poses_count",
        "enrolled_image",
        "enrolled_image_left",
        "enrolled_image_right",
        "positive_test_image",
    ]
    with open(METADATA_CSV_PATH, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=csv_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(all_subjects)

    scenario_counts: dict[str, int] = {}
    for tc in test_cases:
        sc = str(tc.get("scenario", "NORMAL"))
        scenario_counts[sc] = scenario_counts.get(sc, 0) + 1

    test_cases_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_citation": citation_summary,
        "total_cases": len(test_cases),
        "positive_cases": pos_counter,
        "negative_cases": TARGET_NEGATIVE_CASES,
        "scenario_breakdown": scenario_counts,
        "cases": test_cases,
    }
    TEST_CASES_PATH.write_text(
        json.dumps(test_cases_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    MANIFEST_PATH.write_text(
        json.dumps(
            {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "total_benchmark_photos": 950,
                "breakdown": {
                    "enrolled_3pose": "250 subjects x 3 angles (front, left, right) = 750 photos",
                    "test_positive": "100 genuine separate camera photos (non-AI, non-synthetic)",
                    "test_negative": "100 distinct unregistered people (60 PICS Utrecht + 40 PICS Aberdeen)",
                },
                "official_sources": OFFICIAL_SOURCES,
                "records": manifest_records,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # Sinkronkan database SQLite (hapus MHS-2026-251..300 lama, update 250 subjek + 3 pose)
    sys.path.insert(0, str(PROJECT_ROOT / "backend"))
    from app import database

    with sqlite3.connect(str(database.SQLITE_DB_PATH)) as conn:
        conn.execute("DELETE FROM patients WHERE person_id LIKE 'MHS-2026-%'")
        conn.commit()

    database._INITIALIZED = False
    database.init_sqlite_db()

    # Pastikan enrolled_poses_count = 3 tercatat untuk seluruh 250 subjek benchmark
    with sqlite3.connect(str(database.SQLITE_DB_PATH)) as conn:
        conn.execute(
            "UPDATE patients SET enrolled_poses_count = 3 WHERE person_id LIKE 'MHS-2026-%'"
        )
        conn.commit()

    diag = database.get_database_diagnostics()

    print("\n=== DATASET RESMI 950 FOTO MULTI-POSE SELESAI DIBANGUN ===", flush=True)
    print(f"  Enrolled Benchmark (250 x 3 sisi) : {enrolled_photo_count} foto")
    print(f"  Test Positive (Foto Kamera Asli)  : {pos_counter} foto")
    print(f"  Test Negative (Impostor Resmi)    : {TARGET_NEGATIVE_CASES} foto")
    print(f"  TOTAL DATASET BENCHMARK RESMI     : {enrolled_photo_count + pos_counter + TARGET_NEGATIVE_CASES} foto")
    print(f"  Subjek Webcam Kustom Dipertahankan: {len(custom_subjects)} profil")
    print(f"  Distribusi Skenario Uji           : {scenario_counts}")
    print(f"  Database SQLite                   : {diag.get('tables')}")


if __name__ == "__main__":
    main()
