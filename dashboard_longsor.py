import json
import time
from datetime import datetime
import pandas as pd
import paho.mqtt.client as mqtt
import requests
import streamlit as st

# ================= 1. KONFIGURASI =================
MQTT_BROKER = "broker.emqx.io"
MQTT_PORT = 1883
MQTT_TOPIC = "aya/iot/longsor01"

# Membaca Token & Chat ID secara aman dari Secrets Streamlit
TELEGRAM_TOKEN = st.secrets["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = st.secrets["TELEGRAM_CHAT_ID"]
ALERT_COOLDOWN_SEC = 30
# ====================================================

st.set_page_config(
    page_title="LandSense - Early Warning Longsor",
    page_icon="🏔️",
    layout="wide",
)

if "history" not in st.session_state:
    st.session_state.history = []
if "last_alert_time" not in st.session_state:
    st.session_state.last_alert_time = 0
if "last_status" not in st.session_state:
    st.session_state.last_status = "AMAN"


# ================= 2. FUNGSI TELEGRAM & LOGIKA =================
def kirim_telegram(pesan: str) -> bool:
    if "ISI_BOT_TOKEN" in TELEGRAM_TOKEN or not TELEGRAM_TOKEN.strip():
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": pesan,
        "parse_mode": "Markdown",
    }
    try:
        r = requests.post(url, json=payload, timeout=5)
        return r.status_code == 200
    except Exception:
        return False


def evaluasi_risiko(moist_p: float, tilt_p: float, moist_k: float, tilt_k: float):
    max_moist = max(moist_p, moist_k)
    max_tilt = max(tilt_p, tilt_k)

    if max_tilt >= 30.0 or (max_tilt >= 20.0 and max_moist >= 75.0) or max_moist >= 85.0:
        return "BAHAYA", "🔴"
    elif max_tilt >= 15.0 or max_moist >= 60.0:
        return "SIAGA", "🟡"
    else:
        return "AMAN", "🟢"


def ambil_data_mqtt():
    hasil = {"data": None, "error": None}

    def on_connect(client, userdata, flags, rc):
        if rc == 0:
            client.subscribe(MQTT_TOPIC)
        else:
            hasil["error"] = f"Gagal terhubung ke broker (rc={rc})"

    def on_message(client, userdata, msg):
        try:
            hasil["data"] = json.loads(msg.payload.decode())
            client.disconnect()
        except Exception as e:
            hasil["error"] = f"Format JSON tidak valid: {e}"

    try:
        client = mqtt.Client()
        client.on_connect = on_connect
        client.on_message = on_message
        client.connect(MQTT_BROKER, MQTT_PORT, 60)

        start = time.time()
        client.loop_start()
        while hasil["data"] is None and hasil["error"] is None and (time.time() - start) < 4.0:
            time.sleep(0.1)
        client.loop_stop()
    except Exception as e:
        hasil["error"] = str(e)

    return hasil["data"], hasil["error"]


# ================= 3. ANTARMUKA DASHBOARD =================
st.title("🏔️ Dashboard Pemantauan Dini Tanah Longsor")
st.caption(
    f"Broker: `{MQTT_BROKER}:{MQTT_PORT}` | Topik: `{MQTT_TOPIC}` | Sumber Daya: Baterai + Panel Surya")

with st.sidebar:
    st.header("⚙️ Kontrol & Pengujian")
    auto_refresh = st.toggle("Pemantauan Real-Time (Auto Refresh)", value=True)
    st.divider()
    st.subheader("Uji Koneksi Bot Telegram")
    if st.button("🔔 Kirim Pesan Tes ke Telegram", use_container_width=True):
        if kirim_telegram("✅ *Tes Koneksi Berhasil!* Bot Peringatan Dini Longsor sudah aktif."):
            st.success("Pesan tes masuk ke Telegram!")
        else:
            st.error(
                "Gagal kirim. Cek Token, Chat ID, dan pastikan bot sudah di-Start.")

    if st.button("🗑️ Reset Grafik & Log", use_container_width=True):
        st.session_state.history = []
        st.rerun()

data_baru, err_mqtt = ambil_data_mqtt()

if err_mqtt:
    st.error(f"Koneksi MQTT Bermasalah: {err_mqtt}")

if data_baru:
    waktu_skrg = datetime.now().strftime("%H:%M:%S")
    mp = float(data_baru.get("moist_punggung", 0))
    tp = float(data_baru.get("tilt_punggung", 0))
    mk = float(data_baru.get("moist_kaki", 0))
    tk = float(data_baru.get("tilt_kaki", 0))
    batt = float(data_baru.get("batt_volt", 0))
    rssi = int(data_baru.get("rssi_lora", 0))

    status, ikon = evaluasi_risiko(mp, tp, mk, tk)

    st.session_state.history.append({
        "Waktu": waktu_skrg,
        "Kelembapan Punggung (%)": mp,
        "Kelembapan Kaki (%)": mk,
        "Kemiringan Punggung (°)": tp,
        "Kemiringan Kaki (°)": tk,
        "Baterai (V)": batt,
        "Status": status,
    })
    st.session_state.history = st.session_state.history[-50:]

    now_ts = time.time()
    if status in ["SIAGA", "BAHAYA"]:
        if (status != st.session_state.last_status) or (
            now_ts - st.session_state.last_alert_time >= ALERT_COOLDOWN_SEC
        ):
            pesan_alert = (
                f"{ikon} *PERINGATAN DINI LONGSOR — STATUS {status}*\n"
                f"Waktu: `{waktu_skrg} WIB`\n\n"
                f"⛰️ *Punggung Bukit:* Kelembapan *{mp}%* | Kemiringan *{tp}°*\n"
                f"🏞️ *Kaki Bukit:* Kelembapan *{mk}%* | Kemiringan *{tk}°*\n"
                f"🔋 Baterai: `{batt}V` | 📶 Sinyal LoRa: `{rssi} dBm`\n\n"
                f"⚠️ _Segera lakukan pemantauan lapangan dan kesiapsiagaan evakuasi!_"
            )
            if kirim_telegram(pesan_alert):
                st.toast(
                    f"Notifikasi {status} terkirim ke Telegram!", icon="📲")
                st.session_state.last_alert_time = now_ts

    st.session_state.last_status = status

    if status == "BAHAYA":
        st.error(f"### {ikon} STATUS LERENG: BAHAYA — POTENSI LONGSOR TINGGI!")
    elif status == "SIAGA":
        st.warning(
            f"### {ikon} STATUS LERENG: SIAGA — PENINGKATAN KEJENUHAN / KEMIRINGAN")
    else:
        st.success(f"### {ikon} STATUS LERENG: AMAN — KONDISI LERENG STABIL")

    c1, c2, c3 = st.columns(3)
    with c1:
        st.subheader("⛰️ Titik 1: Punggung Bukit")
        st.metric("Kelembapan Tanah", f"{mp:.1f} %")
        st.metric("Sudut Kemiringan", f"{tp:.1f} °")
    with c2:
        st.subheader("🏞️ Titik 2: Kaki Bukit")
        st.metric("Kelembapan Tanah", f"{mk:.1f} %")
        st.metric("Sudut Kemiringan", f"{tk:.1f} °")
    with c3:
        st.subheader("⚡ Telemetri & Daya Surya")
        st.metric("Tegangan Baterai", f"{batt:.2f} V")
        st.metric("Sinyal Radio LoRa", f"{rssi} dBm")

if st.session_state.history:
    df = pd.DataFrame(st.session_state.history)
    st.divider()
    g1, g2 = st.columns(2)
    with g1:
        st.subheader("📈 Tren Kelembapan Tanah (%)")
        st.line_chart(df.set_index("Waktu")[
                      ["Kelembapan Punggung (%)", "Kelembapan Kaki (%)"]])
    with g2:
        st.subheader("📐 Tren Pergeseran Kemiringan (°)")
        st.line_chart(df.set_index("Waktu")[
                      ["Kemiringan Punggung (°)", "Kemiringan Kaki (°)"]])

    with st.expander("📋 Lihat Log Data Masuk"):
        st.dataframe(df.iloc[::-1], use_container_width=True)
else:
    st.info("⏳ Menunggu paket data dari Wokwi... Pastikan simulasi di Wokwi sedang berjalan (Running).")

if auto_refresh:
    time.sleep(2)
    st.rerun()
