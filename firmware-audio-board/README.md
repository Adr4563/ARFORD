# Firmware de la placa de audio — ESP32-S3-AUDIO-Board

Firmware que convierte la **Waveshare ESP32-S3-AUDIO-Board** en una **tarjeta de sonido USB** (USB Audio Class 2.0) para la Raspberry Pi de ARFORD.

Con esto, la placa aporta el hardware que a ARFORD le faltaba —micrófonos y altavoz— y la Pi la ve como un dispositivo de audio más, sin protocolos propios ni nada por red.

> **Estado: funcionando.** Verificado en la Pi el 4 de octubre de 2026.
>
> - ✅ La Raspberry Pi la reconoce como tarjeta de sonido: `card 1: Lora Audio Board`, visible en `arecord -l` y en `aplay -l`. El USB cambió de identidad, de `303a:1001` (puerto serie) a `303a:8000` (audio).
> - ✅ **Micrófono:** entrega señal real — RMS 148.6, pico 738 sobre 48.000 muestras. El STT de la Pi transcribe en 1.57 s con ella. La señal es **floja** (hay que amplificarla ~20× antes de pasarla a whisper), así que conviene hablarle de cerca.
> - ⚠️ **Altavoz:** `aplay` reproduce sin errores, pero no está confirmado de oído.

> **El nombre USB sigue siendo `Lora Audio Board`**, aunque el robot ahora se llame Romeo: lo fija `CONFIG_UAC_TUSB_PRODUCT` en `sdkconfig.defaults`, y la placa **ya flasheada** sigue reportando el valor viejo. El `sdkconfig.defaults` de este repo ya dice `Romeo Audio Board`, pero eso solo tendrá efecto al reflashear (modo BOOT, ver más abajo). Hasta entonces, los comandos de este README y el parámetro `mic_dispositivo` tienen que usar `Lora`.

---

## Por qué así

La placa venía con el firmware **Xiaozhi**, un asistente de voz chino que manda el audio a sus propios servidores. Servía para comprobar que el hardware funciona, pero no encaja en ARFORD: habla chino, depende de servidores externos y usa un protocolo propio.

Se evaluaron tres caminos:

| Camino | Por qué se descartó o eligió |
|---|---|
| Servidor `xiaozhi-esp32-server` en la Pi | ❌ Pide 4-8 GB de RAM y duplica el LLM y el TTS que ARFORD ya tiene |
| Protocolo propio por puerto serie | ❌ Hay que inventar y mantener el protocolo a los dos lados |
| **Tarjeta de sonido USB (UAC)** | ✅ **Elegido.** La Pi la trata como audio estándar: `arecord` y `aplay` funcionan sin escribir nada |

La ventaja decisiva del UAC es que el STT que ya funciona en la Pi (`romeo_drivers/_stt_engine.py`, whisper-tiny a 2.45 s por frase) recibe el audio **sin ningún cambio**: para él es un micrófono normal del sistema.

---

## Cómo queda el flujo

```
Micrófonos ──> ES7210 ──I2S──> ESP32-S3 ──USB (UAC)──> Raspberry Pi
                                                          │
                                                          ├─> STT (whisper-tiny, español)
                                                          ├─> orchestrator_node
                                                          └─> Piper (voz es_MX)
                                                          │
 Altavoz <── ES8311 <──I2S── ESP32-S3 <──USB (UAC)────────┘
```

La placa **no** hace reconocimiento de voz ni síntesis: solo capta y reproduce. Todo el procesamiento sigue en la Pi. Ver el [README del workspace](../ros2_ws/README.md) para esa parte.

---

## Hardware

Datos tomados del diagrama oficial de pines de Waveshare.

### Códecs

| Chip | Función | Dirección I2C |
|---|---|---|
| **ES8311** | Códec de salida (altavoz), mono | `0x18` |
| **ES7210** | ADC de entrada (micrófonos), 4 canales TDM | `0x40` |
| **TCA9555** | Expansor de E/S | `0x20` |
| PCF85063 | Reloj de tiempo real (sin usar aquí) | `0x51` |

### Pines

| Señal | GPIO |
|---|---|
| I2C SDA | 11 |
| I2C SCL | 10 |
| I2S MCLK | 12 |
| I2S BCLK (SCLK) | 13 |
| I2S LRCK (WS) | 14 |
| I2S DOUT (hacia el ES8311, altavoz) | **16** |
| I2S DIN (desde el ES7210, micrófonos) | **15** |

> ⚠️ **El diagrama oficial de Waveshare da estos dos pines al revés** (`DOUT=15`, `DIN=16`). Dos proyectos independientes de la comunidad para esta misma placa coinciden en que el correcto es `DIN=15` / `DOUT=16`, y el síntoma lo confirma: con el mapeo oficial el micrófono devolvía **ceros exactos sin un solo error en el log**, que es justo lo que ocurre al leer el pin del altavoz esperando encontrar micrófono. Los demás pines del diagrama oficial sí son correctos.
| Habilitación del amplificador (PA_EN) | **EXIO8** del TCA9555, no un GPIO |

El amplificador NS4150B **no se enciende con un GPIO del chip**: cuelga del expansor TCA9555, en el bit 0 del puerto 1. Sin activarlo, el altavoz no suena aunque el ES8311 esté bien configurado. Es el fallo más probable al primer intento.

---

## Compilar y grabar

Requiere **ESP-IDF v5.4.2** o superior. En la Raspberry Pi (arquitectura arm64):

```bash
# Una sola vez
git clone -b v5.4.2 --depth 1 --recursive --shallow-submodules \
    https://github.com/espressif/esp-idf.git ~/esp-idf
cd ~/esp-idf && ./install.sh esp32s3

# En cada sesión
. ~/esp-idf/export.sh

# Compilar y grabar
cd firmware-audio-board
idf.py set-target esp32s3
idf.py build
idf.py -p /dev/ttyACM0 flash monitor
```

La placa aparece como `/dev/ttyACM0` en la Pi. Para confirmar cuál es, con ruta estable:

```bash
ls -l /dev/serial/by-id/
# usb-Espressif_USB_JTAG_serial_debug_unit_28:84:85:B2:BF:BC-if00 -> ../../ttyACM0
```

---

## Comprobar que funciona

Tras grabar y reconectar, la Pi debería listarla como dispositivo de audio:

```bash
arecord -l      # tiene que aparecer la placa como captura
aplay -l        # y como reproducción

# Grabar 5 segundos y transcribir con el STT que ya está montado
arecord -D plughw:CARD=Lora -f S16_LE -r 16000 -c 1 -d 5 /tmp/prueba.wav
~/.romeo/venv/bin/python ~/romeo-stt/scripts/bench_stt.py --wav /tmp/prueba.wav
```

Si `arecord -l` no muestra nada, el firmware no está enumerando como UAC: mirar la salida de `idf.py monitor`.

---

## Volver atrás

El firmware Xiaozhi original está respaldado **completo** (los 16 MB de flash):

```
Raspberry Pi: ~/xiaozhi-firmware-backup.bin
md5: a217bc9cecac925846bd26ca81574b86
```

Para restaurarlo:

```bash
~/.romeo/venv/bin/esptool --port /dev/ttyACM0 --baud 921600 \
    write-flash 0x0 ~/xiaozhi-firmware-backup.bin
```

Con eso la placa vuelve a ser el asistente Xiaozhi tal como vino de fábrica.

---

## Estado y riesgos

### Errores reales encontrados al ponerlo en marcha

Los cuatro se descubrieron compilando y grabando, no leyendo documentación. Quedan aquí porque son trampas repetibles con estos componentes:

1. **`bus_handle` obligatorio en I2C.** `audio_codec_i2c_cfg_t` exige el manejador del bus desde IDF 5.3. Sin él, `audio_codec_new_i2c_ctrl()` devuelve `NULL` **en silencio**, y el códec falla luego con un engañoso `Wrong codec config` que hace pensar que el chip no responde.
2. **`rx_handle` / `tx_handle` obligatorios en I2S.** Mismo patrón: en IDF 5.x el bus I2S no lo crea `esp_codec_dev`, hay que instalarlo antes con `i2s_new_channel()` y pasarle los manejadores. Con `NULL` **compila igual**, pero el códec se queda sin camino de datos.
3. **Las direcciones I2C van en formato de 8 bits.** `audio_codec_ctrl_i2c.c` hace `.device_address = (i2c_cfg->addr >> 1)`. El diagrama de Waveshare las da en 7 bits (`0x18`, `0x40`), así que hay que duplicarlas: **`0x30` y `0x80`**, que es justo lo que definen `ES8311_CODEC_DEFAULT_ADDR` y `ES7210_CODEC_DEFAULT_ADDR`. Pasar el valor de 7 bits produce NACK.
   El TCA9555 es la excepción: se maneja con la API cruda de IDF, que usa 7 bits sin desplazar.
4. **`set_mute_cb` y `set_volume_cb` devuelven `void`**, no `esp_err_t`.

### Resuelto: el micrófono ya entrega señal

Durante un tiempo el micrófono devolvía **ceros exactos** (RMS 0.0), sin un solo error en el log. Las dos hipótesis que se barajaban eran:

- **DIN y DOUT intercambiados.** El diagrama de Waveshare dice `GPIO15 = DOUT` y `GPIO16 = DIN`; una fuente de la comunidad lo dice al revés (y es la que usa este firmware: `DIN=15` / `DOUT=16`).
- **TDM contra I2S estándar.** El firmware de fábrica configuraba el ES7210 en **TDM de 4 canales** (`MIC1`–`MIC4`); aquí está en Philips estéreo con 2 micrófonos.

Medido en la Pi el 4 de octubre de 2026, el micrófono **entrega señal real** (RMS 148.6, pico 738) y el STT transcribe con ella, así que el mapeo `DIN=15`/`DOUT=16` con Philips estéreo es el correcto. Queda sin aclarar por qué antes daba ceros: puede haber sido un cable o una placa sin reflashear.

Si vuelve a dar silencio, sigue disponible la **compilación de diagnóstico** (`sdkconfig.diag` + `ROMEO_MODO_DIAG`), que no activa el USB de audio —así conserva el puerto serie y sus logs— y mide el nivel de señal en las cuatro combinaciones posibles.

### Corregido (21 dic 2026): altavoz distorsionado y micrófono débil

Compilado sin errores contra IDF 5.5.1 + `esp_codec_dev` 1.3.5 y flasheado en la placa el 21 dic 2026 (esptool 5.1.0, binario combinado en 0x0). Windows la enumera como **Romeo Audio Board** (VID 303A, PID 8000). Tras flashear hay que desconectar y reconectar el USB sin BOOT: el reinicio por RTS no la saca del modo descarga.

1. **Altavoz recortado (distorsión).** `esp_codec_dev` traduce el volumen 0–100 a −50…0 dB y además le suma 3.6 dB de "ganancia de hardware" (`20·log10(3.3/5.0)`, que se resta en `es8311_set_vol`). Con el host al 100 % —valor por defecto en Windows y ALSA— el DAC quedaba en **+3.6 dB, por encima de la escala completa**, y la voz recortaba antes de llegar al NS4150B. Por eso sonaba igual de mal en la Pi que en la PC. Ahora el volumen del host se escala a `0–VOLUMEN_MAX` (75 → máximo real −8.9 dB). Ajustable en `romeo_audio_main.c`.
2. **Micrófono débil.** Con los 4 micrófonos activos el driver del ES7210 pasa solo a **TDM**, pero el I2S los leía en estándar estéreo y no separaba los slots. Ahora el RX va en TDM de 4 slots, igual que el firmware de fábrica (Xiaozhi), y se entrega solo el slot 0 (micrófono derecho; el slot 1 es la referencia del altavoz para AEC, el 2 el micrófono izquierdo). La ganancia baja de 37.5 a **30 dB** porque la señal ya no llega atenuada: si queda floja, subir `GANANCIA_MIC_DB`. **Ojo:** la amplificación ×20 que hace la Pi sobre esta señal probablemente sobre; revisarla tras reflashear.
3. **Golpe al encender.** El amplificador (EXIO8) se enciende ahora al final, con los códecs abiertos, 100 ms después y partiendo de la salida a 0.
4. **Búferes DMA** de 6 a 8 descriptores (120 ms) para reducir chasquidos.

Se mantiene 16 kHz (la comunidad recomienda 48 kHz contra chasquidos periódicos en UAC, pero el STT trabaja a 16 kHz; cambiarlo solo si aparecen clics cada 1–2 s).

**Medido en Windows (WASAPI, 16 kHz, volumen del sistema al 100 %):**

| Prueba | Resultado |
|---|---|
| Ruido de fondo (2 s en silencio) | pico −36 dBFS, RMS −50 dBFS |
| Voz a distancia de uso (6 s) | pico 22 % FS (−13 dBFS), RMS −30 dBFS, sin recortes; antes 3–8 % FS |
| Altavoz captado por el mic (tono 440 Hz a −6 dBFS + barrido 200–4000 Hz) | pico 40 % FS, sin recortes; nivel crece con la frecuencia (sonido acústico, no la referencia AEC), así que `SLOT_MIC = 0` es correcto |
| 3.er armónico del tono de 440 Hz | −20 dB respecto al fundamental (probablemente el altavoz pequeño en graves; pendiente de confirmar de oído) |

La normalización del STT en la Pi (`_stt_engine.py`) no necesita cambios: `GANANCIA_MAX = 20` es un tope, no una ganancia fija; normaliza el pico a 0.9 y con el nivel nuevo aplica unas ×4.

Pendiente: confirmar de oído que el altavoz no suena rasposo al 100 % (si suena bajo, subir `VOLUMEN_MAX` a 80–85; si rasposo, bajar a 65–70) y comprobar la transcripción con frases reales, porque una prueba con Whisper *tiny* devolvió "hola hola hola…".

### Al grabar se pierde el acceso por USB

Cuando TinyUSB toma el bus, la placa deja de exponer puerto serie: las tres interfaces USB pasan a ser de clase Audio, `/dev/ttyACM0` desaparece y `esptool` ya no puede alcanzarla.

**Para volver a grabarla hay que entrar en modo descarga físicamente:** mantener pulsado **BOOT**, desconectar y reconectar el USB, y soltar. No hay alternativa por software.

---

## Archivos

| Archivo | Qué es |
|---|---|
| `main/romeo_audio_main.c` | El firmware |
| `main/idf_component.yml` | Dependencias (`usb_device_uac`, `esp_codec_dev`) |
| `main/CMakeLists.txt` | Componente principal |
| `CMakeLists.txt` | Proyecto |
| `sdkconfig.defaults` | Target, flash de 16 MB y PSRAM octal |
