# Workspace ROS 2 de ARFORD

Documentación técnica de los 4 paquetes ROS 2 del robot ARFORD. Para saber qué es ARFORD, su hardware, los modelos de IA y los datos que usa, ver el [README principal](../README.md).

> **Estado:** **funcionando en el robot.** Compilado con `colcon build` y ejecutado con `ros2 launch` en la Raspberry Pi (ROS 2 lyrical sobre Ubuntu), con la PC sirviendo el LLM, STT, SER, TER y TTS. Se han probado el flujo de un turno hablado completo, la Trivia, el juego de caras, la capa afectiva y el panel en vivo. La sección [Verificación](#verificación) describe las comprobaciones.

---

## Contenido

- [Paquetes](#paquetes)
- [Nodos](#nodos)
- [Tópicos y servicios](#tópicos-y-servicios)
- [Interfaces (`romeo_interfaces`)](#interfaces-romeo_interfaces)
- [Configuración](#configuración)
- [Instalación y ejecución](#instalación-y-ejecución)
- [Verificación](#verificación)
- [Flujo de un turno](#flujo-de-un-turno)
- [Capa afectiva](#capa-afectiva)
- [Decisiones de diseño](#decisiones-de-diseño)
- [Migración desde el proyecto original](#migración-desde-el-proyecto-original)
- [Limitaciones conocidas](#limitaciones-conocidas)

---

## Paquetes

```
ros2_ws/src/
├── romeo_interfaces/            mensajes y servicios (ament_cmake)
│   ├── msg/  FaceCommand, MotionCommand, UserInput
│   └── srv/  Speak, PlayMusic, DetectEmotion
├── romeo_drivers/               3 LifecycleNode de hardware (ament_python)
│   └── romeo_drivers/
│       ├── communication_node.py        voz, música y entrada por teclado
│       ├── expression_faces_node.py  cámara → emoción + cara animada
│       ├── moving_control_node.py       motores (Serial → ESP32-S3)
│       ├── _voice_backends.py, _music_player.py, _stt_engine.py
│       ├── _face_display.py, face_viewer.py, _emotion_detector.py
│       ├── _cart_serial.py
│       └── data/  faces/ (mp4 + gif), musica/ (mp3), modelos/ (onnx)
├── romeo_brain/                 el "cerebro" (ament_python)
│   └── romeo_brain/
│       ├── orchestrator_node.py         máquina de estados de la conversación
│       ├── _ros_bridge.py               publishers y clientes de servicio
│       ├── agente_trivia.py, agente_chat.py
│       ├── llama_client.py              HTTP directo a Ollama
│       ├── preguntas.py
│       └── data/  preguntas.jsonl
└── romeo_bringup/               launch + parámetros (ament_cmake)
    ├── launch/romeo_bringup.launch.py
    └── config/romeo_params.yaml
```

`romeo_bringup` usa `ament_cmake` porque no tiene nodos Python propios, solo `launch/` y `config/`. Es el patrón habitual en los paquetes que solo lanzan el sistema, y no cambia la forma de invocarlo.

---

## Nodos

| Nodo | Paquete | Tipo | Responsabilidad |
|---|---|---|---|
| `orchestrator_node` | `romeo_brain` | `Node` | Máquina de estados de la sesión (Trivia / Chat libre): enrutamiento, corrección, reacciones, llamadas a Ollama y memoria episódica |
| `communication_node` | `romeo_drivers` | `LifecycleNode` | Comunicación verbal y no verbal: síntesis de voz, música, y entrada por micrófono (STT local) o teclado |
| `expression_faces_node` | `romeo_drivers` | `LifecycleNode` | Muestra la cara animada y detecta la emoción del usuario por cámara |
| `moving_control_node` | `romeo_drivers` | `LifecycleNode` | Traduce `MotionCommand` al protocolo Serial del ESP32-S3 |

Los tres drivers son `LifecycleNode`: `on_configure` prepara los objetos **sin tocar el hardware**, y solo `on_activate` abre el Serial, precarga la voz o muestra la primera cara. El launch los configura y los activa automáticamente al arrancar, sin necesidad de un lifecycle manager externo.

### Qué archivo es nodo y qué archivo es librería

Son **4 nodos** en total, pero bastantes más archivos. Lo que define un nodo es el `console_scripts` del `setup.py`: solo esos se lanzan con `ros2 run`. Los demás son librerías, y el **guion bajo inicial** lo marca.

La regla: el nodo habla con ROS 2 (tópicos, servicios, parámetros, lifecycle) y delega el trabajo real; la librería hace el trabajo y **no importa `rclpy`**. Hoy se cumple sin excepción: `rclpy` solo aparece en esos 4 archivos, y en ninguna de las 16 librerías.

| Nodo | Sus librerías | Qué encapsulan |
|---|---|---|
| `communication_node` | `_voice_backends.py` | Piper (síntesis de voz) |
| | `_music_player.py` | `mpv` (reproducción de música) |
| | `_stt_engine.py` | sherpa-onnx + VAD (transcripción) |
| `expression_faces_node` | `_face_display.py` | `mpv` (backend DRM) / Tkinter (backend PC) |
| | `face_viewer.py` | el visor Tkinter, **lanzado como subproceso** |
| | `_emotion_detector.py` | ONNX (YuNet + FER+) |
| `moving_control_node` | `_cart_serial.py` | `pyserial` y el protocolo del ESP32-S3 |
| `orchestrator_node` | `_ros_bridge.py` | publishers y clientes de servicio del cerebro |
| | `agente_trivia.py`, `agente_chat.py` | los 2 agentes (solo chat usa LLM) |
| | `agente_chat.py`, `agente_trivia.py`, `llama_client.py`, `preguntas.py` | los dos agentes, Ollama, dataset |

**Por qué no están fusionadas dentro de cada nodo**, aunque la carpeta quede plana:

- **Se pueden usar sin ROS 2.** `scripts/bench_stt.py` importa `_stt_engine` directamente, y `scripts/stt_server.py` lo expone por HTTP (`romeo.sh api`). Si viviera dentro de `communication_node.py`, importarlo arrastraría `rclpy` y el benchmark no correría en una máquina sin ROS 2 — que es justo donde se mide.
- **`face_viewer.py` no puede fusionarse:** `_face_display.py` lo ejecuta por ruta como proceso aparte, así que tiene que ser un archivo suelto en disco.
- **Cambian por razones distintas.** Si el firmware del ESP32-S3 cambia el protocolo, se toca `_cart_serial.py`; si se pasa de tópico a action, se toca `moving_control_node.py`. Juntarlos obliga a leer lo uno para cambiar lo otro.
- **Tamaño.** Fusionar dejaría `communication_node.py` en ~830 líneas mezclando lifecycle con Piper, `mpv` y sherpa-onnx, contra las ~310 de hoy.

El mismo criterio decide qué se vuelve nodo: hardware o red → nodo; cálculo local → librería. Por eso `enrutar()` (microsegundos, sin hardware) es una librería y no un servicio ROS 2.

---

## Tópicos y servicios

| Nombre | Tipo | Origen → destino | Notas |
|---|---|---|---|
| `/romeo/user_input` | tópico `UserInput` | `communication_node` → `orchestrator_node` | Une en un solo tópico la voz transcrita y el teclado |
| `/romeo/face_command` | tópico `FaceCommand` | `orchestrator_node` → `expression_faces_node` | |
| `/romeo/motion_command` | tópico `MotionCommand` | `orchestrator_node` → `moving_control_node` | |
| `/romeo/speak` | servicio `Speak` | `orchestrator_node` → `communication_node` | **Bloquea** hasta terminar de hablar |
| `/romeo/play_music` | servicio `PlayMusic` | `orchestrator_node` → `communication_node` | Bloquea solo si `esperar=true` |
| `/romeo/detect_emotion` | servicio `DetectEmotion` | `orchestrator_node` → `expression_faces_node` | **Bloquea**, ~8-9 s en el peor caso |

Las llamadas a Ollama **no** pasan por ROS 2: `llama_client.py` usa HTTP directo desde `romeo_brain`, porque no es hardware.

---

## Interfaces (`romeo_interfaces`)

### Mensajes

| Mensaje | Campos |
|---|---|
| `FaceCommand` | `string face_name`: `happy` \| `sad` \| `angry` \| `content` \| `speaking` \| `countdown` |
| `MotionCommand` | `string command`: `F` \| `B` \| `SL` \| `SR` \| `RL` \| `RR` \| `S` \| `ROTATE360` |
| `UserInput` | `string text`, `string source`: `voice_board` \| `stdin` |

Los valores de `MotionCommand` son los mismos comandos de texto que ya entiende el firmware del ESP32-S3 (ver el [protocolo de motores](../README.md#protocolo-de-motores)).

### Servicios

| Servicio | Petición | Respuesta |
|---|---|---|
| `Speak` | `string text` | `bool success` |
| `PlayMusic` | `string filename`, `bool esperar` | `bool reproducido` |
| `DetectEmotion` | — | `string emotion` (`Feliz` \| `Triste` \| `Enojado` \| `Neutral` \| `""`), `float32 confidence`, `bool detected` |

`DetectEmotion` devuelve `detected=false` si no hay cámara, si faltan dependencias (`onnxruntime`, `opencv`, `picamera2`) o si no detectó ninguna cara. **Nunca** propaga una excepción al orquestador.

`PlayMusic` con `esperar=true` se usa en las preguntas musicales, donde la canción es el enunciado y el usuario no puede responder antes de escucharla. Con `esperar=false` devuelve en cuanto empieza la reproducción.

---

## Configuración

### Argumentos del launch

| Argumento | Por defecto | Efecto |
|---|---|---|
| `mic_activo` | `true` | `false` desactiva el STT y deja solo el teclado |
| `carrito_port` | `/dev/ttyACM0` | Puerto Serial del ESP32-S3 |
| `chat_model` | `gemma3:4b` | Se pasa al orquestador como `CHAT_MODEL` |
| `trivia_corrector_model` | `gemma3:4b` | Se pasa como `TRIVIA_CORRECTOR_MODEL` |
| `chat_server_host` | `http://<ROMEO_PC>:11434` | Se pasa como `CHAT_SERVER_HOST` |
| `stt_servidor` | `http://<ROMEO_PC>:8082` | Servidor de STT, SER y TER. Vacío = transcribir en la Pi |
| `tts_servidor` | `http://<ROMEO_PC>:8083` | Servidor de TTS. Vacío = sintetizar en la Pi |

### Parámetros ROS 2 (`src/romeo_bringup/config/romeo_params.yaml`)

| Nodo | Parámetro | Por defecto |
|---|---|---|
| `communication_node` | `voz_motor` | `vits` (`vits` \| `piper`) |
| `communication_node` | `voz_vits_dir` | `/home/pi/.romeo/modelos/vits-piper-es_MX-claude-high` |
| `communication_node` | `mic_activo` | `true` |
| `communication_node` | `mic_dispositivo` | `Board: USB Audio` (subcadena del nombre; `""` = default del sistema) |
| `communication_node` | `stt_motor` | `nemo` (`nemo` \| `whisper`) |
| `communication_node` | `stt_tam` | `small` (solo con `stt_motor: whisper`) |
| `communication_node` | `stt_hilos` | `3` |
| `expression_faces_node` | `fer_continuo` | `true` |
| `expression_faces_node` | `fer_fps` | `5.0` |
| `expression_faces_node` | `fer_bajo_demanda` | `true` (analiza caras solo mientras alguien habla) |
| `expression_faces_node` | `fer_ventana_seg` | `1.5` |
| `expression_faces_node` | `fer_resolucion` | `[320, 240]` |
| `expression_faces_node` | `fer_modelo` (`ROMEO_FER_MODELO`) | `ferplus` en el código; el `lanzar_romeo.sh` usa `hsemotion` (EfficientNet-B0, AffectNet) |
| `moving_control_node` | `carrito_port` | `/dev/ttyACM0` |
| `orchestrator_node` | `perfil_afectivo` | `OPTIMISTIC` (`OPTIMISTIC` \| `EMPATHETIC`) |

`perfil_afectivo` es el *Robot Affective Profile* de la capa afectiva (ver [Capa afectiva](#capa-afectiva)). El motor de voz lo decide enteramente `communication_node`.

### Variables de entorno de `romeo_brain`

| Variable | Por defecto | Uso |
|---|---|---|
| `CHAT_SERVER_HOST`, `CHAT_MODEL`, `TRIVIA_CORRECTOR_MODEL` | ver [Modelos](../README.md#modelos-de-lenguaje-ollama) | Conexión con Ollama. El launch las fija a partir de sus argumentos |
| `ROMEO_TEMPERATURA_CHAT` | `0.7` | Temperatura del chat |
| `ROMEO_MAX_FRASES`, `ROMEO_MAX_FRASES_CONSEJO` | `3`, `4` | Largo máximo de la respuesta |
| `ROMEO_TURNOS_HISTORIAL` | `6` (`lanzar_romeo.sh` usa `3`) | Turnos que recuerda el chat |
| `ROMEO_TRAZA_AFECTO` | `~/romeo_afecto.jsonl` | Traza del cálculo afectivo para la página `/calculo` del panel |
| `PERF_MUESTREO_SEG` | `5` | Intervalo de muestreo de CPU y RAM |
| `CHAT_LIBRE_REGISTRO` | `~/.romeo/chat_libre_training/conversaciones.jsonl` | Archivo del registro del Chat libre |
| `CHAT_LIBRE_REGISTRAR` | `1` | `0` o `false` desactiva el registro |
| `ROMEO_EMPATIA`, `ROMEO_ANIMO_V/A/D`, `ROMEO_DECAIMIENTO`, `ROMEO_LATENCIA` | los del perfil | Pisan un valor del perfil afectivo sin crear otro |
| `ROMEO_PASO_DECAIMIENTO` | `20.0` | Segundos entre pasos de vuelta al ánimo base |
| `ROMEO_AEB_TONO` | `auto` | Tono afectivo en el chat: `auto` (solo modelos sin fine-tuning), `1` siempre, `0` nunca |
| `ROMEO_AEB_MOVIMIENTO` | `1` | `0` desactiva el gesto físico del AEB |

### Variables de entorno de `romeo_drivers` (STT)

Los parámetros ROS 2 `stt_tam` y `stt_hilos` tienen prioridad sobre `ROMEO_STT_TAM` y `ROMEO_STT_HILOS`: `communication_node` los pasa al constructor de `ReconocedorVoz`. Las demás solo se configuran por entorno.

| Variable | Por defecto | Uso |
|---|---|---|
| `ROMEO_STT_MOTOR` | `nemo` | Motor de STT en la PC: `nemo` o `whisper` |
| `ROMEO_STT_MODELOS_DIR` | `~/.romeo/modelos` | Carpeta de los modelos de sherpa-onnx |
| `ROMEO_STT_TAM` | `tiny` | Modelo de whisper (lo sobreescribe `stt_tam`) |
| `ROMEO_STT_HILOS` | `2` | Hilos de onnxruntime (lo sobreescribe `stt_hilos`) |
| `ROMEO_STT_IDIOMA` | `es` | Idioma del audio |
| `ROMEO_STT_NORMALIZAR` | `1` | `0` desactiva la normalización de volumen |
| `ROMEO_VAD_UMBRAL` | `0.5` | Umbral del VAD Silero (bajado de 0.75: el micrófono de la placa da señal baja). Subirlo si el ruido ambiente dispara voz |
| `ROMEO_MIN_SILENCIO` | `0.6` | Segundos de silencio para dar la frase por terminada |
| `ROMEO_PICO_MINIMO` | `0.01` | Pico mínimo para no descartar la grabación como silencio |
| `ROMEO_VENTANA_SER`, `ROMEO_VENTANA_TER` | `1` (el `lanzar_romeo.sh` usa `5`) | Tamaño de ventana para suavizar SER/TER (mediana de las últimas N frases) |

La normalización **no es opcional en la práctica**: el micrófono de la placa entrega la señal muy floja (pico del 26-31 % de la escala hablándole de cerca), y con ese nivel whisper alucina en vez de transcribir — devolvía `[MÚSICA]` o repetía "hola, hola, hola…". Ver el detalle en `_stt_engine.py`.

### Modelos de STT (una sola vez)

Con `stt_servidor` configurado, que es lo normal, la Pi solo necesita `silero_vad.onnx`; los demás modelos van en la PC y se instalan con `bash modelos/instalar_modelos.sh`. Lo de abajo es para transcribir en la Pi con whisper.

```bash
mkdir -p ~/.romeo/modelos && cd ~/.romeo/modelos
wget https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-tiny.tar.bz2
tar xvf sherpa-onnx-whisper-tiny.tar.bz2 && rm sherpa-onnx-whisper-tiny.tar.bz2
wget https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx
```

`silero_vad.onnx` es el VAD: sin él, `transcribir()` sigue funcionando (y el bench también), pero **no se puede escuchar el micrófono en continuo**, que es justo lo que hace `communication_node`.

---

## Instalación y ejecución

Requisitos: la Pi del robot corre **Ubuntu con ROS 2 lyrical** (`source /opt/ros/lyrical/setup.bash`); en otra máquina sirve cualquier ROS 2 reciente. Además `mpv` y **Ollama**. Todos los comandos se ejecutan desde la carpeta `ros2_ws`.

```bash
# 1. Dependencias del sistema y de Python
sudo apt install mpv
pip install -r src/romeo_drivers/requirements.txt
pip install -r src/romeo_brain/requirements.txt
# picamera2 viene con Raspberry Pi OS; no se instala con pip.
# piper-tts lo instala el requirements.txt de romeo_drivers: es la voz de ARFORD.

# 2. Compilar
colcon build --symlink-install
source install/setup.bash

# 3. Tener Ollama en marcha en la PC con el modelo descargado
#    (ollama pull gemma3:4b) y los servidores stt_server.py y tts_server.py

# 4. Lanzar todo
ros2 launch romeo_bringup romeo_bringup.launch.py
```

Variantes:

```bash
ros2 launch romeo_bringup romeo_bringup.launch.py mic_activo:=false
ros2 launch romeo_bringup romeo_bringup.launch.py carrito_port:=/dev/ttyUSB0
```

### Micrófono y altavoz comparten dispositivo

Los dos son la misma placa, así que el micrófono capta la propia voz de ARFORD. Si no se hiciera nada, el STT la transcribiría como si fuera el usuario y ARFORD se respondería en bucle. `communication_node` descarta lo que llegue del micrófono mientras está hablando (`Speak`) o mientras suena una canción con `esperar=true`.

La música de fondo (`esperar=false`) **sí puede colarse**: ese servicio vuelve en cuanto lanza `mpv`, así que el nodo no sabe cuándo termina de sonar. Es una limitación conocida y está anotada en el código.

---

## Verificación

```bash
ros2 node list
# communication_node, expression_faces_node, moving_control_node, orchestrator_node

ros2 lifecycle get /communication_node
# debe decir "active" pocos segundos después de arrancar

ros2 topic echo /romeo/user_input
# al escribir en la terminal, el texto aparece aquí

ros2 service call /romeo/speak romeo_interfaces/srv/Speak "{text: 'probando la voz'}"
```

**Prueba completa:** escribe tu nombre cuando ARFORD te salude, pide Trivia, elige un tema y contesta una pregunta con respuesta numérica (por ejemplo, una multiplicación). Comprueba que ARFORD dice el veredicto, cambia de cara y, si la pregunta lo tiene configurado, se mueve y reproduce música.

---

## Flujo de un turno

### Chat libre

1. Llega el texto por `/romeo/user_input`.
2. `enrutar()` lo clasifica como Chat libre (sin LLM).
4. `agente_chat` arma el *system prompt* (base, trato y tono del AEB, o el caso de `seguridad.py`) y `llama_client` genera la respuesta con `CHAT_MODEL`.
6. `FaceCommand` `speaking` → `Speak` (bloquea) → `FaceCommand` `content`.

### Trivia

1. Al decir «trivia», Romeo avisa cómo salir y empieza sin pedir tema.
2. `preguntas.preguntas_mezcladas()` arma una cola de 5 preguntas al azar, sin repetir y sin las de canciones. Al vaciarse se recarga sola.
3. Se hace la pregunta con la cara `speaking` y `Speak`.
4. Con la respuesta, `agente_trivia.juzgar()` hace dos llamadas al LLM: una decide SI o NO y otra escribe el comentario, con el tono de `aeb.tono_trivia()`.
5. La reacción sigue un **orden estricto**: primero `Speak` (bloquea) y después la cara del veredicto, que sale del dataset.
6. Se pasa a la siguiente pregunta. El juego termina cuando la persona pide salir, y ahí Romeo dice el marcador.

### Juego de emociones

1. Se elige al azar una de las emociones que pide la pregunta y se publica esa cara como referencia.
2. ARFORD lo pide por voz: "¡Hazme una cara de feliz!".
3. `DetectEmotion` captura y clasifica la cara (hasta 15 intentos).
4. El veredicto compara la emoción pedida con la detectada. ARFORD dice una frase fija ("¡Correcto!" o "¡Incorrecto!") y luego cambia la cara, suena la música y se mueven los motores.
5. La tanda completa corre de una vez, sin volver al bucle principal entre preguntas.

### Salir de Trivia a mitad de una pregunta

Si el mensaje contiene una frase de `frases.SALIR_TRIVIA` o `frases.TEMA_PERSONAL`, Romeo dice el marcador y sale. Si además contó algo (más de 4 palabras), el chat le responde en el mismo turno. No se consulta al LLM para decidirlo.

---

## Capa afectiva

Sigue el framework de la tesis de Rocha et al. (UFF): PULSE → ROSE → AEB. Todo vive en `romeo_brain` y es aritmética, sin LLM ni hardware.

| Componente | Archivo | Qué hace en ARFORD |
|---|---|---|
| **PULSE** (ánimo del usuario) | `estado_afectivo.py` | En cada frase lee la voz (SER), el texto (TER) y la cara (FER), convierte cada una a VAD y las fusiona pesando por su confianza. El juego de caras no entra: ahí la persona imita, no expresa lo que siente |
| **ROSE** (ánimo de Romeo) | `estado_afectivo.EstadoAfectivo` | `empatizar()` acerca el ánimo al del usuario según la empatía del perfil; `decaer()` lo devuelve a la base según el tiempo real transcurrido |
| **AEB** (cómo lo expresa) | `aeb.py` | `mapear()` devuelve `{estado, emocion, nivel (L0-L4), cara, tono, movimiento, musica}`. El orquestador decide qué usa |

Qué parámetros del AEB se usan y dónde:

- **Cara de reposo** (la que pone Romeo mientras escucha): en todos los modos.
- **Tono**: en Chat libre (`_TONOS`) y en el comentario de la Trivia (`_TONOS_TRIVIA`), como guías, sin frases fijas. Nivel L1-L2 o L3-L4. `lanzar_romeo.sh` fija `ROMEO_AEB_TONO=1`.
- **Movimiento**: gesto de ida y vuelta desde L2. Feliz: avanza y vuelve. Enojado: retrocede y vuelve. Triste: no se mueve.
- **Música**: no se usa; las canciones del robot son de la trivia y no expresan un ánimo.

Las caras del veredicto de la trivia y del juego de caras no las toca el AEB: salen del dataset y del propio juego. Con tristeza, Romeo mantiene la cara normal (`ROMEO_CARA_TRISTE=1` la vuelve a mostrar).

Cada paso del cálculo se registra en `traza_afectiva.py` y se ve en vivo en la página `/calculo` de `pruebas/panel_robot/panel.py`.

### Panel en vivo (`pruebas/panel_robot/panel.py`, puerto 8090)

El panel lee el log de `ros2 launch` y muestra en vivo lo que entiende y responde Romeo, los cuadros de la cámara, el ánimo (VAD) y el perfil actual. Incluye botones de control que publican en `/romeo/user_input` y se atienden **antes del lock de turno**, así que funcionan aunque Romeo esté hablando o pensando:

| Botón / control | Qué hace | ¿Toca el afecto? |
|---|---|---|
| **Entrar a la trivia** (`__BOTON_TRIVIA__`) | Arranca la trivia directamente | No |
| **Cambiar perfil** (`__BOTON_PERFIL__`) | Alterna OPTIMISTIC ↔ EMPATHETIC en caliente, conservando el ánimo actual (solo cambia empatía, base y decaimiento) | No |
| **Transformación** (`__BOTON_CARAS__`) | Reproduce la secuencia de caras bostezo → pingpong → transformación | No |
| **Cuadro de texto** (`__DECIR__`) | Romeo dice el texto escrito por TTS, como un altavoz manual | **No** — no mueve el ánimo ni cuenta como turno |

Las **órdenes directas** por voz ("pon cara feliz", "gira 360", "ponte triste", "transforma") se interpretan **antes** de la capa afectiva: se ejecutan sin pasar por PULSE/ROSE/AEB y no mueven el ánimo de Romeo.

---

## Decisiones de diseño

- **`Speak` es un servicio síncrono, no una action.** Se renuncia a la cancelación y al streaming a cambio de simplicidad; en el original ya nada usaba el streaming.
- **Orden voz → cara → (música + motores en paralelo).** Es un requisito del diseño. Lo garantiza `orchestrator_node.py::_reaccionar_veredicto()`, que espera la respuesta de `Speak` antes de publicar lo demás.
- **Llamar a servicios desde un callback sin bloqueo mutuo (deadlock).** `client.call()` se queda bloqueado con un `SingleThreadedExecutor`; la solución es `call_async()` con una espera activa corta y un `MultiThreadedExecutor`. Está documentado en `romeo_brain/_ros_bridge.py::_llamar_servicio_sync()` y es lo más fácil de romper al modificar este código.
- **Degradación elegante.** Sin cámara, carrito o `mpv`, el nodo correspondiente sigue vivo y responde `detected=false` o `success=false`, sin lanzar nunca una excepción no controlada. El robot sigue conversando.
- **"Salir" termina la sesión, no el proceso.** En el original, "salir" cerraba el script. Aquí ARFORD se despide y queda lista para el siguiente usuario, como corresponde a un robot desplegado (`orchestrator_node.py::_finalizar_sesion()`).
- **Mandan las mediciones de latencia.** El LLM, el STT y el TTS se movieron a la PC porque con todo dentro la Pi llegaba a 3.3 GB de RAM y un turno tardaba ~40 s. Ninguna capa nueva (tópicos, servicios, DDS) debería añadir una latencia perceptible a la conversación.
- **STT: NVIDIA FastConformer en la PC, por medición.** Transcribe mejor en español y es unas 4 veces más rápido que whisper-base (ver `_stt_engine.py`). Whisper queda como alternativa con `ROMEO_STT_MOTOR=whisper`.
- **Recursos muy limitados.** La Pi 4 no tiene GPU y reparte la CPU entre los nodos, el VAD, la decodificación de video y la cámara; la PC tiene 8 GB de RAM y corre gemma3:4b en CPU. Por eso Ollama atiende una petición a la vez y FER solo analiza mientras alguien habla.

---

## Migración desde el proyecto original

| Original (`deploy-raspberry-standalone/`) | Nuevo | Paquete |
|---|---|---|
| `Orchestrator_Management.py` | `orchestrator_node.py` | `romeo_brain` |
| `Agents/Agent_Router.py` | `orchestrator_node.enrutar()` | `romeo_brain` |
| `Agents/Agent_Corrector.py` | `agente_trivia.py` | `romeo_brain` |
| `Agents/Agent_Behavior.py` | `agente_trivia.py` | `romeo_brain` (ya no toca hardware; recibe un `bridge`) |
| `Clients/Llama_Client.py` | `llama_client.py` | `romeo_brain` |
| `preguntas.py` | mismo nombre | `romeo_brain` |
| `personalidad.py` | **eliminado** — la personalidad viene horneada en los fine-tunes, así que el system prompt siempre salía vacío (los valores OCEAN están en el [README principal](../README.md)) | — |
| — | `_ros_bridge.py` (nuevo) | `romeo_brain` |
| `voz_server.py` | **eliminado** — la página web y la voz por teléfono se reemplazaron por el micrófono de la placa + `_stt_engine.py` | — |
| `Clients/Voice_Output_Client.py` | `_voice_backends.py` | `romeo_drivers` (`communication_node`) |
| `Clients/Musica_Client.py` | `_music_player.py` | `romeo_drivers` (`communication_node`) |
| `display.py` + `face_viewer.py` | `_face_display.py` + `face_viewer.py` | `romeo_drivers` (`expression_faces_node`) |
| `Clients/Camara_Client.py` + `ai-camera/reconocer_emocion.py` | `_emotion_detector.py` | `romeo_drivers` (`expression_faces_node`) |
| `Clients/Carrito_Client.py` | `_cart_serial.py` | `romeo_drivers` (`moving_control_node`) |
| `mecanum_car_esp32s3.ino` | **sin cambios** | fuera de este repositorio |

**No se portaron** las herramientas de entrenamiento, porque no forman parte del robot en ejecución: `router_training/`, `chat_training/`, `trivia_training/`, `salida_trivia_training/`, `personalidad_training/`, `chat_libre_training/`, `excel_a_jsonl.py` y `perf_report.py`. Se siguen usando desde el repositorio original.

---

## Limitaciones conocidas

- **`ROTATE360` sin calibrar.** Son 6 pulsos de `RR` aproximados, y no se sabe cuántos grados gira cada uno.
- **El micrófono da la señal muy floja.** Funciona (RMS 148.6 medido en la Pi), pero la normalización de `_stt_engine.py` tiene que amplificar al tope (20×) para que el STT no alucine, y el umbral del VAD se bajó a 0.5 (de 0.75) para que detecte la voz. Hablarle de cerca sigue siendo necesario.
- **El audio depende de pipewire.** `sounddevice` aborta si no hay servidor de audio, en vez de caer a ALSA. Si el micrófono deja de funcionar, comprobar `systemctl --user is-active pipewire-pulse` antes de buscar en otro sitio.
- **Sin streaming por ROS 2.** `llama_client.py` admite streaming token a token (`on_token`), pero `Speak` recibe el texto completo.
- **TTS sin respaldo local automático.** El `tts_server.py` de la PC ofrece dos motores (`vits` por defecto y `supertonic`, voz infantil), pero si el servidor remoto no contesta ARFORD **no cae** a síntesis local: avisa en el log y no dice esa frase (edge-tts se eliminó por sintetizar en la nube).
- **Juego de emociones lento.** Un turno tarda ~16.8 s: cámara 8.7 s (52 %), voz 4.8 s (28.5 %) y LLM 3.3 s (19.4 %).
- **La música de fondo se cuela en el micrófono.** `PlayMusic` con `esperar=false` devuelve en cuanto lanza `mpv`, así que `communication_node` no sabe cuándo termina de sonar y no puede silenciar el STT ese rato. Con `Speak` y con `esperar=true` sí se silencia.
- **Sin watchdog en los motores.** Si `orchestrator_node` muere justo después de publicar `F`, el carrito sigue andando: nadie manda `S`. Conviene un timeout en `_cart_serial.py`.
- **Una sola pregunta por tema compartido.** `preguntas.py` ya no parte la columna `tema` por `/`, así que una pregunta pertenece a un único tema. El dataset hoy no usa esa capacidad; si hiciera falta, necesita un separador que no aparezca en los nombres de los temas (`Socialización / presentación - Nivel 1` lleva uno dentro).
- **La memoria episódica es compartida entre usuarios** y devuelve la *respuesta vieja de ARFORD*, no lo que contó el usuario. Sin stemming: `partido` y `partidos` no suman overlap, así que engancha menos de lo que parece.
