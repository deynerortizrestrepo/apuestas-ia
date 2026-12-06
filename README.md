# Apuestas IA v2: experimento de predicción deportiva (gratis)

GitHub corre gratis un modelo estadístico dos veces al día. El modelo descarga datos de football-data.co.uk, calcula probabilidades de resultado, goles, córners y tarjetas, y deja un **resumen del día** en este repositorio. Tú se lo pasas a Claude, Claude revisa noticias y arma la combinada con las cuotas de tu casa, y la registras con **un clic**. Al día siguiente el sistema revisa qué acertó, mide si le gana al mercado y se recalibra solo. **Costo: $0.**

```
GitHub Actions                          Tú (5-10 min)                    Claude (Proyecto)
 8:17 p. m. -> resumen de MAÑANA        pegas el enlace del resumen ->   busca noticias, filtra
 6:17 a. m. -> evalúa ayer + resumen    le das las cuotas de tu casa ->  arma la combinada
               de HOY                   clic en el enlace "picks"   <-   te da el enlace
 issue "picks" -> registra y cierra
        ^_____________ memoria: registro/ (predicciones, picks, calibración) ____________|
```

## Qué cambió frente a la v1

| v1 | v2 |
|---|---|
| Había que esperar 2-3 meses para saber si el modelo servía | **Backtest** con 2 temporadas reales en 1 minuto (`registro/backtest.txt`) |
| Copiar líneas y editar `picks.csv` a mano | **Un clic** en un enlace que te da Claude |
| Cuota de cierre siempre a mano | **Automática** para 1X2, doble oportunidad y 2.5 goles |
| Solo se guardaban ~25 candidatas por día | Se guardan **todas** las probabilidades de todos los partidos |
| Un resumen a las 6:17 a. m. (justo para partidos de las 7:30) | También uno **la noche anterior** |
| Goles solo con goles; árbitro siempre aplicado | Goles + tiros a puerta + Dixon-Coles + cuotas; árbitro solo informativo (el backtest mostró que empeoraba) |
| Calibración con un factor por familia | Calibración logística por mercado y lado, con el backtest como base |
| — | Columna `cuota_min`: comparas con tu casa sin hacer cuentas |
| — | Aviso opcional por Telegram |

---

## PARTE 1. Montar el repositorio (una sola vez, ~20 min)

1. Crea una cuenta gratis en https://github.com.
2. Arriba a la derecha: **+ → New repository**. Nombre `apuestas-ia`, elige **Public** (minutos ilimitados y Claude puede leer el resumen directo) y crea el repositorio.
3. Haz clic en **uploading an existing file** y arrastra el contenido de la carpeta descomprimida: `scripts/`, `registro/`, `salida/`, `claude/`, `docs/`, `README.md`, `requirements.txt` y `.gitignore`. **Commit changes**.
4. **Archivo del flujo automático** (la carpeta `.github` empieza con punto y casi nunca se sube arrastrando):
   - **Add file → Create new file**.
   - Nombre exacto: `.github/workflows/diario.yml` (las barras crean las carpetas).
   - Pega el contenido de `diario.yml` del zip y **Commit changes**.
5. **Settings → Actions → General → Workflow permissions**: marca **Read and write permissions** y guarda.
6. Verifica que **Settings → General → Features → Issues** esté activado (viene activado por defecto). Es lo que permite registrar con un clic.

> Si sabes usar git, es más fácil: `git clone`, copias todo (incluida `.github`) y `git push`.

## PARTE 2. Primera corrida (incluye el backtest)

1. Pestaña **Actions → Apuestas IA → Run workflow**, deja `resumen_hoy` y pulsa **Run workflow**.
2. La primera vez tarda 2-4 minutos porque corre el **backtest**. Espera el ✅.
3. Abre `registro/backtest.txt`. Ahí ves, con partidos reales de las últimas temporadas:
   - qué tan bien predice cada tipo de mercado (columna `skill`),
   - si cuando dice 75% pasa 75% (calibración),
   - cómo le habría ido a las candidatas y a combinadas de 5 patas,
   - **si le gana o no a la cuota de cierre** (sección 5). Esta es la pregunta clave del experimento.
4. Abre `salida/ultimo_resumen.txt`: es el resumen del día. Si dice "No hay partidos", es normal en días sin fútbol de esas ligas.

Desde ahora corre solo: **8:17 p. m.** (resumen de mañana) y **6:17 a. m.** (evalúa ayer y rehace el de hoy). GitHub a veces retrasa estas corridas entre 5 y 30 minutos.

## PARTE 3. Crear el Proyecto en Claude (una sola vez)

1. En claude.ai: **Projects → Create project**, nombre `Apuestas IA`.
2. En las **instrucciones del proyecto** pega todo `claude/instrucciones_proyecto.md`.
3. Activa la **búsqueda web** (Claude la necesita para las noticias).

> Sin proyectos: pega las instrucciones al inicio de cada chat. Con ChatGPT o Gemini funciona igual; la memoria vive en tus archivos, no en la IA.

## PARTE 4. Rutina diaria (5-10 min)

Puedes hacerla **la noche anterior** (después de las 8:30 p. m.) o **en la mañana**. Los id (C1, C2...) se conservan entre las dos corridas.

1. Abre un **chat nuevo dentro del proyecto** y escribe:
   `Resumen: https://raw.githubusercontent.com/TU_USUARIO/apuestas-ia/main/salida/ultimo_resumen.txt`
   (Si Claude no puede abrirlo, copia el texto del archivo en GitHub y pégalo.)
2. Claude investiga y te devuelve 8-12 ids con su `cuota_min`.
3. Abre tu casa (autorizada por Coljuegos) y responde: `C1 1.30, C4 1.45, C7 1.28 ...` (o `C5 no hay`).
   - Atajo: cualquier pata cuya cuota en tu casa sea **menor que `cuota_min`** ya sabes que no vale la pena.
4. Claude arma la combinada y te da **un enlace** como este:
   `https://github.com/TU_USUARIO/apuestas-ia/issues/new?title=picks&body=2026-12-06,C1@1.30,C7@1.28`
5. Abre el enlace (con tu sesión de GitHub iniciada) y pulsa **Create** (o **Submit new issue**). En un minuto el bot registra la combinada en `registro/picks.csv`, te responde en el issue con la cuota total y lo cierra.
   - Alternativa sin issues: **Actions → Apuestas IA → Run workflow**, acción `picks`, y pegas `2026-12-06,C1@1.30,C7@1.28` en "texto".

**Opcional, para córners y tarjetas:** antes del partido mira otra vez la cuota y pídele a Claude el enlace de `cierre` (o usa la acción `cierre` en Run workflow). Para 1X2, doble oportunidad y 2.5 goles **no hace falta**: el sistema toma el cierre de football-data.

**Al día siguiente:** nada. El nuevo resumen trae cómo le fue al modelo y a tu combinada.

## PARTE 5. Cómo leer los resultados (revisión semanal)

En `registro/rendimiento.txt` (también va al final de cada resumen):

- **skill real vs skill backtest**: si el real se mantiene cerca del backtest, el modelo funciona igual en vivo. Si cae mucho, algo cambió.
- **Modelo vs cuota de cierre**: si el Brier del modelo es mayor que el del mercado, el mercado sabe más (es lo normal en 1X2). Donde hay más esperanza es en córners y tarjetas en casas blandas, que es justo lo que solo puedes medir con tus registros.
- **Corrección de calibración**: cómo queda un 75% del modelo después de corregir (p. ej. `ambos_si 75%→70%`).
- **CLV automático**: positivo de forma sostenida = tomas cuotas mejores que el cierre. Es la mejor señal temprana de que hay ventaja real.
- **Combinadas**: resultado en unidades y lo que el modelo esperaba. Con cuota ~6 perderás la mayoría de los días: juzga el sistema por CLV y calibración, no por rachas.

Para rehacer el backtest (por ejemplo, después de cambiar parámetros): **Run workflow → backtest**.

## PARTE 6. Personalizar

Todo se edita en GitHub con el lápiz ✏️:

- **Ligas**: `scripts/comun.py`, diccionario `LIGAS` (E1 Championship, N1 Holanda, P1 Portugal, T1 Turquía...). Después corre `backtest`.
- **Modelo**: al inicio de `scripts/modelo.py` (`PESO_TIROS`, `W_MERCADO`, `K_EQUIPO`, `USAR_ARBITRO`...). Cambia una cosa a la vez y compara el backtest.
- **Selección de candidatas**: `scripts/seleccion.py` (`P_MIN`, `P_MAX`, `P_OBJETIVO`, `MAX_CANDIDATOS`).
- **Margen exigido**: `MARGEN_SEGURIDAD` en `scripts/generar_resumen.py` (3% por defecto).
- **Horarios**: los dos `cron` de `.github/workflows/diario.yml` están en UTC (Bogotá = UTC−5). Si cambias el de la noche, cambia también la línea `if [ "$CRON" = "17 1 * * *" ]`.
- **Árbitro manual** (solo informativo): issue con título `arbitro` y cuerpo `2026-12-06;Real Madrid;Getafe;Nombre Árbitro`.

## PARTE 7. Aviso por Telegram (opcional, 5 min)

1. En Telegram habla con **@BotFather**, envía `/newbot` y guarda el **token**.
2. Escríbele cualquier cosa a tu bot nuevo. Luego abre en el navegador `https://api.telegram.org/bot<TOKEN>/getUpdates` y copia el número de `"chat":{"id": ...}`.
3. En GitHub: **Settings → Secrets and variables → Actions → New repository secret**. Crea `TELEGRAM_TOKEN` y `TELEGRAM_CHAT_ID`.

Desde la siguiente corrida te llegan los candidatos al celular con el enlace del resumen para Claude.

## PARTE 8. Ir más lejos (opcional)

- **Que Claude haga el paso 1 solo**: si tu plan de Claude permite tareas programadas, puedes pedirle que todos los días a las 8:45 p. m. lea el enlace `raw` del resumen, haga la investigación y te deje la lista corta lista. Tú solo llegas con las cuotas.
- **Correrlo con la API de Claude dentro de GitHub**: posible, pero cuesta dinero por uso y no aporta mucho, porque las cuotas de tu casa igual hay que mirarlas a mano.
- **Cuotas automáticas de tu casa**: las casas colombianas no tienen API gratis. Copiarlas tú es la parte manual que queda.

## Problemas comunes

| Síntoma | Causa / solución |
|---|---|
| ❌ en "Guardar en el repositorio" con `permission denied` | Falta el paso 5 de la Parte 1. |
| El issue `picks` no hace nada | El título debe ser exactamente `picks` (o `cierre`, `arbitro`) y abrirlo tu cuenta, la dueña del repo. Revisa la pestaña Actions. |
| El bot responde "No hay candidatos para la fecha" | La fecha del enlace debe ser la del RESUMEN (la primera línea). |
| "No hay partidos" un día con partidos | `fixtures.csv` de football-data aún no tiene esa fecha (cubre solo los próximos días y se actualiza varias veces por semana). Vuelve a correr más tarde. |
| Las selecciones tardan en resolverse | football-data publica resultados con 1-3 días de retraso. Normal. |
| "SIN HISTORIAL" en un equipo | Recién ascendido sin datos de la temporada anterior, o nombre distinto. El modelo lo trata como equipo promedio: ojo. |
| El flujo dejó de correr solo | GitHub pausa los cron tras 60 días sin actividad. Entra a Actions y reactívalo. |

## Qué hace el modelo (para tu informe)

- **Goles / 1X2 / ambos marcan**: Poisson con fuerzas de ataque y defensa por equipo, en casa y fuera. Los goles esperados mezclan goles reales (40%) y tiros a puerta convertidos a goles (60%), que tienen menos ruido. Si football-data trae xG, también se mezcla. Corrección **Dixon-Coles** para 0-0, 1-0, 0-1 y 1-1. Si hay cuotas de 1X2 y 2.5, los goles esperados se mezclan 50/50 con los que implica el mercado (`W_MERCADO`).
- **Córners y tarjetas**: la misma estructura de fuerzas con el total en **binomial negativa**; la dispersión se mide sobre lo que el modelo no explica.
- **Ponderación temporal y suavizado**: cada mercado tiene su propia vida media y su propio suavizado hacia el promedio de liga (los córners necesitan mucho más suavizado que los goles).
- **Árbitro**: se calcula cuánto se desvía cada árbitro de lo esperado, pero **no se aplica** por defecto: en el backtest de la Premier 2024-25 y 2025-26 empeoraba la predicción de tarjetas. Se muestra para que Claude lo considere.
- **Calibración**: logística por mercado y lado (más/menos), ajustada con el backtest y actualizada cada día con resultados reales (que pesan 3 veces más).
- **Evaluación**: Brier, *skill* frente a la tasa histórica de cada mercado, calibración por tramos, comparación con la cuota de cierre y CLV.

**Hallazgos del backtest con 3.504 partidos reales (2024-25 y 2025-26, 5 grandes ligas, sin cuotas):** el modelo quedó bien calibrado en la zona de apuesta (dijo 70-80% → pasó 75%). La mejora frente a la tasa histórica es clara para gana local / gana visitante (skill ~0.10), casi nula en empate y ambos marcan, y pequeña en goles, córners y tarjetas (~0.01-0.02). El informe completo está en `docs/backtest_referencia.txt`; tu primera corrida lo rehace con datos que sí incluyen cuotas. Calibrado no es lo mismo que rentable: para ganar, la cuota de tu casa tiene que superar la `cuota_min`, y eso solo lo dirán tus registros.

**Limitaciones:** no usa alineaciones ni lesiones (eso lo cubre Claude con noticias) y no hay cuotas históricas gratis de córners y tarjetas. La liga colombiana no está en football-data con esas estadísticas.

*Proyecto académico. Sin dinero real hasta tener 2-3 meses de evidencia (sobre todo CLV positivo), y aun así con un tope fijo de pérdidas.*
