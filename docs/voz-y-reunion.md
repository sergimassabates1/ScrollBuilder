# Voz y reuniones

[← README](../README.es.md) · [English](voz-y-reunion.en.md)

## Voz: sin configurar

Con `bandeja[voz]`, pulsa el micro y dicta. Español e inglés, mezclados si quieres, con texto en vivo
y un repaso al parar; en el procesador, sin tarjeta gráfica y sin que el audio salga de tu equipo.
No entiende el catalán.

La primera vez se descarga el modelo (Parakeet Ultra, 490 MB). Usa unos 1,5 GB de memoria mientras
dictas y la suelta a los 10 minutos (`BANDEJA_VOZ_OCIOSO_S=segundos` lo cambia; `nunca`, siempre
cargado). `BANDEJA_PARAKEET_DIR` dice dónde está o se guarda.

En **Ajustes → Voz** solo hay dos cosas:

- **Idioma:** el de las reuniones (en automático se detecta). Al dictar no hace falta elegirlo.
- **Palabras que te salen mal** (hasta 100). **Cómo se escribe bien:** el modelo lo prefiere cuando
  algo suena parecido. **Me sale como** (opcional, varias separadas por comas): se cambia esa
  escritura exacta, en palabras completas; no pongas una palabra que uses de verdad.

### Los nombres que ya conoce

Sin apuntar nada, el dictado tiene en cuenta los nombres de tus proyectos, términos técnicos comunes
y **los nombres de la conversación en la que dictas**: los que Claude ha escrito en ella con mayúscula
o con letras y cifras. Se sacan en tu equipo, sin IA, y no se guardan. Lo que dictas tú no cuenta:
si saliera mal, el error se repetiría.

### Equipos con poca memoria: TinyASR (de prueba)

Apagado de serie. Usa ~0,1 GB de memoria en vez de ~1,5 y baja ~80 MB, pero se equivoca más (FLEURS,
palabras mal en español / inglés: 5,4 % / 8,1 %, frente a 3,3 % / 5,5 % de Parakeet), **no entiende
una mezcla de español e inglés** (se dicta
en el idioma de Ajustes → Voz o, en automático, en el de la app) y en
español las palabras apuntadas casi no le ayudan.

No hay paquete pip: su biblioteca se compila en cada equipo, con [Rust](https://rustup.rs) (probado
solo en Linux x86_64, con el commit `82df8aaa266baacd80f54f80459028dd24e55b31`):

```sh
git clone https://github.com/dkaraush/tinyasr && cd tinyasr && git checkout 82df8aaa266baacd80f54f80459028dd24e55b31
cargo build --release --features c-api
mkdir -p ~/.local/share/bandeja/voz/tinyasr
cc -shared -o ~/.local/share/bandeja/voz/tinyasr/libtinyasr.so \
  -Wl,--whole-archive target/release/libtinyasr.a -Wl,--no-whole-archive -lpthread -ldl -lm
```

Después, arranca con `BANDEJA_TINYASR=on` (`BANDEJA_TINYASR_DIR` dice dónde está). Sigue haciendo
falta `bandeja[voz]`.

### Sin Parakeet, o con un servicio en la nube

`BANDEJA_PARAKEET=off`, o no tener `sherpa-onnx`, devuelve el dictado con Whisper (también en
catalán) y con él la elección: la primera vez que dictas se pregunta cómo transcribir, con tu audio
esperando, entre tu equipo y un servicio compatible con OpenAI (`/audio/transcriptions`): Groq,
OpenRouter, OpenAI u otro con su URL base. Se cambia en Ajustes → Voz. Las claves se guardan en
`~/.config/bandeja/secretos/claves.json` (0600, fuera de cualquier repo; la web solo ve los 4 últimos
caracteres). Con la nube no hay texto en vivo, solo se aplica «Me sale como» y los términos no se
envían. `voz = "local"` en la config salta la pregunta.

## Llamada: hablar con Scroll Builder

No viene encendida y necesita tu clave de un proveedor de voz, que cobra él.

1. Añade `"bandeja.llamada_ext:extension"` a `extensiones` en `~/.config/bandeja/config.toml` y
   reinicia (`systemctl --user restart bandeja` en Linux).
2. **Integraciones** → **Gemini** (clave de [Google AI Studio](https://aistudio.google.com/apikey); en
   el Espacio Económico Europeo, Suiza y Reino Unido el proyecto necesita la facturación activada),
   **Qwen Omni** (clave de [Alibaba Cloud Model Studio](https://modelstudio.console.alibabacloud.com/),
   región Singapur) u **OpenRouter (voz)** (en alfa; clave de [OpenRouter](https://openrouter.ai/settings/keys)
   con saldo, y eliges el modelo).
3. Pega la clave, marca la casilla **«Sí, envío mi voz y el contexto…»** y guarda. Pon el tope al mes.
4. En el **Feed**, elige el proveedor en el selector junto a **«Llamar»** (sale Gemini de serie) y pulsa
   **«Llamar»** (o hazlo desde una conversación). Con el móvil hace falta HTTPS.

Sin la casilla no se envía nada. Si la quitas, o borras o cambias la clave, la llamada en marcha deja de
enviar en unos segundos y se corta. Qué sale de tu equipo y qué hace con ello cada proveedor:
[privacidad](privacidad.md#llamada-de-voz). Por voz puedes encargar trabajo y contestar o descartar
preguntas del Feed; los permisos, las imágenes, las reglas, los objetivos y lo legal o irreversible
los decides en pantalla.

## Reuniones: grabar y leer lo que se dijo

El plugin **Reuniones** viene con Scroll Builder («Más» → «Reuniones»; se fija o se apaga en «Más» →
«Plugins»). Tiene un apartado para **Grabar**, otro con tus **Reuniones** y, si una extensión lo
añade, otros registros (`docs/extensiones.md`).

| Con qué grabas | Qué recoge | Dónde |
|---|---|---|
| **Este móvil / Este dispositivo** | El micrófono del dispositivo en el que estás («Este móvil» en pantalla táctil, «Este dispositivo» en el resto) | Cualquier navegador con HTTPS |
| **Videollamada en el PC** | Lo que suena en el PC y tu micrófono, por separado | PC con Linux y PipeWire (`pw-record`) |
| **Micrófono del PC** | El micrófono del PC | Ídem |

Solo salen las opciones que tu equipo permite. El buscador mira también lo que se dijo.

Mientras grabas ves el tiempo, el nivel y el texto. Al parar, separa las voces (`Persona 1`,
`Persona 2`…; toca un nombre para cambiarlo) y pide a Claude un título y un resumen.

- Hace falta el Whisper local (`bandeja[voz]`). Para separar voces, `bandeja[reunion]`
  (`sherpa-onnx`; sus modelos, unos 45 MB, se bajan solos).
- El audio se borra al terminar (`[ext.reunion] conservar_audio = true` para guardarlo). A Claude
  solo va el texto.
- **Con el móvil, deja Scroll Builder abierto y la pantalla encendida.** Si se corta la conexión, sigue
  grabando y manda lo que falta al volver. Si el móvil corta el micrófono, te dice cuánto no se grabó. A las 2 h sin
  llegar audio, la reunión se cierra con lo que hay. Cerrar la página pierde lo que quedaba por enviar.
- Reiniciar Scroll Builder termina la grabación del PC con lo que había. La del móvil sigue donde iba si vuelve a
  conectar en 10 minutos.
- Una reunión a la vez, de 4 horas como mucho. **Avisa siempre a los demás de que grabas.**
- En una instalación anterior, añade `bandeja.reunion_ext:extension` a `extensiones` en tu config.
