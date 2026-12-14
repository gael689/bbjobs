# Formularios por búsqueda, buscador de toda la base y recomendados ocultos — plan

> 10/12/2026 · Pedido de Gael a partir de lo que hace Eugenia a mano y de su audio del 04/12/2026.
> Reemplaza a la evaluación psicométrica (Anexo A de `MODULOS-MAILS-IA-PLAN.md`, que se da por
> cerrada: Talency no tiene licencia de ningún test ni psicóloga matriculada; ver §5).
> Todo esto va detrás de `MODULOS_NUEVOS_ACTIVOS`, como el resto de los módulos nuevos.

## 0. Qué pidió Talency

1. **Formularios por búsqueda.** Hoy, cuando una búsqueda avanza, Eugenia arma un Google Form
   (preguntas de desarrollo y de opción múltiple), comparte el link y lee las respuestas una por
   una. Se quiere en BBJobs: por cada búsqueda, la empresa (o Talency) arma un formulario a medida,
   comparte el link, ve las respuestas y un agente de IA las califica según lo que se busca para el
   puesto.
2. **Buscador de toda la base (admin).** Audio de Eugenia, transcripto:
   > "¿Hay alguna parte donde yo pueda ver todos los candidatos que cargaron su CV? […] Tengo 3.500
   > personas que cargaron su CV, y a veces nunca se postula el que realmente estamos buscando […]
   > Estoy buscando un técnico electrónico: ¿hay un lugar donde estén todos y pueda buscar entre los
   > 3.500?"

   Además: buscar por persona, por rubro o por profesión ("contador"), y que la IA califique a la
   base según lo que ella busca.
3. **Recomendados que no se postularon (empresa).** La IA le muestra a la empresa hasta 3 perfiles
   de la base que encajan mucho con la búsqueda y no se postularon, **ocultos**, y la empresa puede
   desbloquear **uno por mes** gratis.

## 1. Lo que ya existe (no se rehace)

| Pieza | Dónde | Estado |
|---|---|---|
| Listado de todos los candidatos para el admin con buscador de texto | `GET /admin/candidates` (`api/v1/admin.py:538`), página `dashboard/admin/candidatos` | **En producción.** `q` busca en nombre, resumen, experiencias (puesto, empresa, descripción), estudios y habilidades. Filtros: edad, género, zona, movilidad, disponibilidad, con CV, nivel educativo. **Es la respuesta inmediata al audio**: Eugenia puede no saber que existe |
| Universo de recomendaciones = postulantes + Base de Talento | `services/ai/pipeline.py:_universe` (:361) | Hecho, detrás de la compuerta y en modo sombra (`ia_recomendaciones_visibles` apagado) |
| Hasta 3 perfiles ocultos de la Base por búsqueda | `RECS_TALENT_FREE_COUNT=3` (10 con pack), filas `locked` sin nombre ni cita (`api/v1/recommendations.py:193`) | Hecho, mismo estado |
| Desbloqueo de perfiles con créditos | `POST /me/company/talent/{id}/unlock` (`api/v1/talent.py:570`), packs de 15 créditos por Mercado Pago | En producción. **No hay desbloqueo gratis mensual** |
| Interpretación de frases en lenguaje natural | `services/ai/search_interpret.py` (avisos) | Patrón reutilizable: catálogo cerrado, validación, caché, presupuesto. Hay que hacer la versión para candidatos |

Lo que **no** existe:
- Búsqueda dentro del **texto del PDF** del CV. `candidate_cv_texts` solo se llena para quien
  aceptó la privacidad 3.0, y se borra si se opone a la IA (`CANDIDATE_AI_MODELS`). No sirve como
  índice de búsqueda común.
- **Rubro** del candidato: `CandidateProfile` no tiene industria; solo los avisos y las empresas.
- Nada de formularios ni preguntas por búsqueda: `Application` solo tiene `cover_letter`.
- El router viejo de tests psicométricos (`api/v1/tests.py`) **está montado sin compuerta** y tiene
  los 3 bugs del Anexo A. Se retira (§2.6).

## 2. Módulo A — Formularios por búsqueda

### 2.1 Qué hace
- Desde una búsqueda (empresa o admin), "Crear formulario": título, instrucciones y preguntas.
- Tipos de pregunta: **texto corto**, **desarrollo**, **opción única**, **opción múltiple**.
  Cada pregunta puede ser obligatoria.
- Por pregunta, opcional: **"qué buscás en esta respuesta"** (guía para la IA) y, en las de opción,
  cuál o cuáles son las respuestas esperadas.
- Un formulario por búsqueda (si hace falta más de uno, se ve después). Se puede cerrar.
- **Compartir link** (§2.2) y ver las respuestas: tabla por persona, detalle con cada respuesta,
  exportar CSV.
- La empresa solo ve formularios y respuestas de sus búsquedas; el admin ve todo.

### 2.2 El link (decidido D1, 10/12/2026: abierto, y se asocia al usuario si coincide)
- **Abierto, como Google Forms.** Cualquiera responde sin cuenta, con nombre, mail y WhatsApp.
  Si entra con la sesión de BBJobs iniciada, esos datos ya vienen completos y la respuesta queda
  asociada directamente.
- **Asociar al usuario existente:**
  - **Por mail (normalizado, exacto):** se asocia sola al candidato y a su postulación a esa
    búsqueda, si la tiene.
  - **Solo por nombre:** **no** se asocia sola, porque hay homónimos y se pegarían respuestas en
    el perfil de otra persona. Aparece como "posible coincidencia: Juan Pérez (#a1b2c3)" y quien
    revisa confirma con un clic.
  - Sin coincidencia: la respuesta queda suelta, con nombre y mail, y se puede asociar después.
- **Consentimiento en el mismo formulario** (Ley 25.326 art. 5 y 6): quién ve las respuestas
  (Talency y la empresa de la búsqueda), para qué, cuánto se guardan, cómo pedir el borrado, y
  una casilla aparte "acepto que una IA ayude a ordenar mis respuestas". Sin esa casilla, la
  respuesta se guarda igual pero no la evalúa la IA.
- **Protección del link:** token largo por formulario, límite de envíos por IP, captcha liviano
  (Turnstile o similar) y una sola respuesta por mail (la segunda reemplaza a la primera).
- **Respuestas de personas sin cuenta:** se borran solas a los **12 meses** (propuesta, a
  confirmar), y el mail del consentimiento sirve para pedir el borrado antes.

### 2.3 Calificación
1. **Opción única y múltiple: la cuenta la hace el código** (aciertos contra lo esperado). Sin IA.
2. **Texto y desarrollo: agente nuevo "Calificador de formularios"**
   (`app/agentes/calificador_formularios.md`, interruptor propio, feature `formularios`).
   - Recibe: los requisitos de la búsqueda (los del agente Requisitos), la pregunta, la guía de
     quien armó el formulario y la respuesta. **Nunca** nombre, mail ni datos del perfil.
   - Devuelve por pregunta: veredicto (cumple / parcial / no cumple / no responde) y la frase
     citada de la respuesta que lo justifica. **El puntaje lo calcula el código**, como en el
     Evaluador.
   - Va por la **clave paga** (tiene datos personales). No entra en `GEMINI_FREE_FEATURES`.
   - Solo para quien marcó la casilla de IA del formulario y, si es usuario, no se opuso a la
     IA en Mi cuenta; los demás aparecen como "sin evaluar por IA" (se leen a mano, como hoy).
   - La IA **no cambia el estado** de la postulación ni descarta a nadie: ordena y explica.
3. **Revisor de preguntas** (al guardar el formulario, sin datos personales, puede ir por la clave
   gratis): avisa si una pregunta pide datos sensibles (salud, religión, política, sindicato, vida
   sexual), edad, género, estado civil o hijos, o si es una pregunta de personalidad. Solo avisa;
   la persona decide.

### 2.4 Límite legal del módulo
- Es un **cuestionario de selección**, no un test psicológico: no mide personalidad ni da un
  perfil. Si se usa para eso, vuelve el problema de la Ley 10.306 (§5).
- Aviso fijo en la pantalla de armado: "No preguntes por salud, religión, política, edad, género,
  estado civil ni hijos" (Ley 23.592 y Ley 25.326 art. 7).
- El candidato ve, antes de responder, quién ve las respuestas (Talency y la empresa de la
  búsqueda) y que una IA ayuda a ordenarlas.

### 2.5 Datos
Tablas nuevas: `job_forms` (job_id, company_id, estado, token), `job_form_questions`,
`job_form_responses` (form_id, nombre, email, whatsapp, candidate_id NULL, application_id NULL,
cómo se asoció: sesión / mail / confirmado a mano, consentimiento de IA, fecha),
`job_form_answers`, `job_form_ai_evals`.
- Todas con `company_id` o colgadas de algo que lo tiene; **cada consulta de empresa filtra por
  `company_id`** y lleva su test de cruce entre empresas.
- FK con `ondelete=CASCADE` hacia el candidato; respuestas en la tupla de
  `account_deletion._tombstone_candidate`; `job_form_ai_evals` también en `CANDIDATE_AI_MODELS`
  (se borra si se opone a la IA).

### 2.6 Retirar lo psicométrico
- Sacar el router `api/v1/tests.py` (hoy público y sin compuerta), modelos y schemas; migración que
  borra las 5 tablas y `Plan.includes_psychometric_results`; sacar `TestSubmission` de
  `account_deletion`.
- Textos públicos: la home dice "Evaluaciones psicométricas opcionales… — Próximamente"
  (`HomeClient.tsx:551`) y las páginas de selección dicen que Talency hace "evaluaciones
  psicométricas" (`lib/seo/seleccion.ts`, 10 lugares). Sin psicóloga, cambiarlos por
  "formularios por búsqueda" / "cuestionarios a medida".

## 3. Módulo B — Buscador de toda la base (admin)

### 3.1 Paso 0 (ya)
Contarle a Eugenia que **Admin → Candidatos** ya busca entre todos por palabra clave ("técnico
electrónico") en perfil, experiencias, estudios y habilidades. Lo que no encuentra es lo que está
solo en el PDF.

### 3.2 Mejoras sin IA
1. **Texto del CV en la búsqueda (decidido D2: de todos los candidatos).** Extraer el texto del PDF en el servidor
   (mismo extractor local, sin Gemini) en una tabla aparte, `candidate_cv_search`, separada de las
   de IA, para que una oposición a la IA no la borre y el buscador siga andando. Índice de texto
   con `unaccent`.
   - Base: el CV se subió para que lo vean Talency y las empresas; buscar dentro de él para
     ofrecerle búsquedas es la misma finalidad. Decisión de Gael; no lo revisó un abogado. Solo lo
     ve el admin (las empresas siguen con la Base de Talento y su consentimiento).
   - Va al borrado de cuenta (`account_deletion`), **no** a `CANDIDATE_AI_MODELS`.
2. **Rubro (decidido D3: (a) + (b)).**
   - (a) los rubros de las búsquedas a las que se postuló (gratis, ya está en la base);
   - (b) clasificar cada puesto de su experiencia (`role_title`) en el catálogo de rubros, una vez
     por candidato y otra vez solo si cambia. Primero por reglas y palabras (gratis); la IA solo
     para los puestos que las reglas no ubican, mandando **solo el título del puesto** (sin datos
     personales, puede ir por la clave gratis).
   - Se guarda de dónde salió cada rubro (postulación o puesto) y el filtro muestra las dos.
3. **Profesión** ("contador"): ya funciona por puesto en `q`; sumar sinónimos simples
   (contador / contadora / contable).
4. **Orden y filtros nuevos:** "se postuló a algo parecido", "actualizó el CV hace menos de X
   meses", rubro. Exportar resultados.

### 3.3 Con IA: "Buscá con IA"
- Eugenia escribe lo que busca en lenguaje natural ("técnico electrónico con experiencia en
  mantenimiento industrial, zona Bahía Blanca") **o elige una de sus búsquedas**.
- Pasos, igual que las recomendaciones:
  1. **Intérprete** (versión candidatos de `search_interpret`): convierte la frase en filtros del
     catálogo (zona, rubro, nivel educativo, años, habilidades) y palabras clave. Sin datos
     personales: puede ir por la clave gratis.
  2. **Filtro y puntaje estructurado** sobre toda la base (código, gratis).
  3. **Embeddings** contra los fragmentos ya indexados (solo 3.0 y sin oposición).
  4. **Evaluador** solo sobre los mejores N (propuesta: 20), con requisito por requisito y cita.
- Nunca Gemini sobre los 3.500 por búsqueda. Tope de gasto por búsqueda y por día, dentro de
  `AI_MONTHLY_BUDGET_USD`. Caché por frase.
- Los que no aceptaron la 3.0 o se opusieron aparecen igual en la lista, marcados "sin evaluar por
  IA".
- Desde un resultado: "Invitar a postularse" a una búsqueda (mail o WhatsApp manual), sin que la IA
  mande nada sola.

## 4. Módulo C — Recomendados ocultos para la empresa, 1 gratis por mes

### 4.1 Qué ya está
Hasta 3 perfiles de la Base por búsqueda, ocultos (`locked`), solo de candidatos con
`visible_in_talent_pool`, 3.0 aceptada y sin oposición a la IA. Desbloquear hoy gasta un crédito
de un pack pago.

### 4.2 Lo nuevo: 1 desbloqueo gratis por mes
- **Propuesta:** al empezar cada mes, la empresa verificada recibe un pack automático de 1 crédito
  (`TalentCreditPack` con `source="mensual"`) que **vence al fin de ese mes** y no se acumula. Así
  el flujo de `unlock` no cambia.
  - Hoy `expires_at` siempre es NULL y `unlock` no lo mira: hay que hacer que lo respete y que use
    primero el crédito que vence antes.
- Pantalla: "Te queda 1 desbloqueo gratis este mes" en Recomendados; después, "comprá un pack".
- **Decidido D4:** el gratis sirve **solo para los recomendados por IA** de sus búsquedas, no para
  la Base de Talento. Por eso el crédito mensual lleva `source="mensual"` y `unlock` lo acepta
  solo si el candidato está en `job_recommendations` de una búsqueda de esa empresa.
- **Decidido (10/12/2026):** todas las empresas reciben desbloqueos gratis **según su plan**
  (columna nueva en `plans`, p. ej. `free_recommendation_unlocks_per_month`); el plan gratis tiene
  **1 por mes calendario** (hora de Argentina), que no se acumula.
- Para mostrárselo a empresas hay que salir del modo sombra (`ia_recomendaciones_visibles`), cosa
  que hoy está planeada en la Fase 5 de `LANZAMIENTO-PLAN.md`.

### 4.3 Legal
Mostrar a una empresa un perfil que no se postuló es una cesión (Ley 25.326 art. 11): solo con el
consentimiento que ya existe (Base de Talento + 3.0), oculto hasta que se desbloquea, y el
candidato ve qué empresa lo desbloqueó (ya existe en
`/me/candidate/talent-pool/visibility`).

## 5. Por qué no tests psicométricos (cerrado)
- En la Provincia de Buenos Aires el diagnóstico de la personalidad con técnicas psicológicas y sus
  informes son ejercicio de la psicología (Ley 10.306, arts. 2 y 4): solo psicólogos matriculados.
  Talency no tiene psicóloga.
- Los tests de personalidad son de nivel C (uso reservado a psicólogos) en la clasificación A/B/C
  de uso de tests.
- Los tests comerciales (PDA, DISC, etc.) son pagos y con licencia; Talency no tiene ninguna.
- Detalle de la investigación del 19/10: `TESTS-PSICOMETRICOS-REFERENCIAS-PLAN.md` en el commit
  `4188bd7`.

## 6. Orden propuesto

| # | Qué | Por qué en este orden |
|---|---|---|
| 0 | Avisarle a Eugenia que Admin → Candidatos ya busca en toda la base | Gratis, hoy |
| 1 | Retirar lo psicométrico y cambiar los textos públicos | Hay un router público con bugs y textos que prometen algo que no se puede dar |
| 2 | Buscador admin sin IA (texto del CV, rubro, sinónimos) | Es lo que pidió en el audio; no depende de prender la IA |
| 3 | Formularios sin IA (armar, link, respuestas, CSV) | Reemplaza el Google Form ya |
| 4 | Calificador de formularios + revisor de preguntas | Necesita la IA prendida |
| 5 | "Buscá con IA" en el admin | Ídem |
| 6 | Desbloqueo gratis mensual | Necesita los recomendados visibles para empresas |

## 7. Al escribir el código (checklist)
- Cargar el skill `gemini-api-dev` antes de tocar Gemini.
- Cada agente nuevo: `services/ai/agentes.py`, su `.md` en `app/agentes/`, `precios.py`,
  `agentes.CODIGO` / `TOKENS_TIPICOS`, y volver a correr `scripts/generar_vista_agentes.py`.
- Cada tabla con datos personales: `account_deletion.py` y, si es de IA, `CANDIDATE_AI_MODELS`.
- Cada consulta de empresa: filtro por `company_id` y test de cruce entre empresas.
- Interruptores nuevos en `NEW_MODULE_SETTINGS` (ocultos con la compuerta cerrada).

## 8. Decisiones (Gael, 10/12/2026)
- **D1** Link del formulario: abierto; se asocia solo por mail, y por nombre solo con confirmación.
- **D2** Texto del CV de todos los candidatos en el buscador del admin.
- **D3** Rubro: de sus postulaciones + clasificación de sus puestos.
- **D4** Desbloqueo gratis mensual: solo sobre los recomendados por IA.

- Desbloqueo gratis: según el plan; el plan gratis, 1 por mes calendario.

Pendiente chica: plazo de borrado de respuestas sin cuenta (propuesta 12 meses).

## 9. Avance
Todo en la rama `feat/formularios-buscador-talency` (sin push ni merge a `main`).

- **Paso 1 — tests psicométricos fuera** (`02fbc76`): router, modelos y schemas fuera; migración
  `c3e5a7b9d1f4` borra las 5 tablas y `plans.includes_psychometric_results`. **Se frena si
  `test_submissions` tiene filas**: antes del deploy hay que mirar en producción (solo lectura) que
  esté vacía. Textos de la home y de las páginas de selección cambiados.
- **Paso 2 — buscador del admin** (`02fbc76`, `3bcf916`): `candidate_cv_search` (migración
  `d4f6b8c0e2a5`) llenado por `cv_search_tick` cada 10 min, sin compuerta (no usa IA); busca en el
  CV y marca "Encontrado en el CV". Rubro por postulaciones **y** por el título de cada puesto
  (`services/rubros.py`, reglas fijas, migración `e5a7c9d1f3b6`). Los sinónimos de profesión ya
  estaban en `job_search.SYNONYM_GROUPS`. **IA para los títulos que las reglas no clasifican (14/12/2026):** agente
  `clasificador_puestos` (`services/ai/rubros_ia.py`, interruptor `rubros_ia_activa` detrás de la
  compuerta, tarea `rubros_ia_tick` cada 10 min, migración `a9c1e3f5b7d0` con
  `experiences.industry_ai_title`). Manda **solo el título** del puesto (sin repetir, tachado de
  mails/teléfonos, 40 por llamada, máx. 3 llamadas por vuelta); la respuesta se valida contra los
  slugs activos de `industries` (lo demás, o «ninguno», = sin rubro) y nunca pisa un rubro de las
  reglas. Un título ya preguntado no se repite. Va por la clave gratis (`rubro_puestos` en
  `GEMINI_FREE_FEATURES`, que no es «solo gratis»): sin cuota cae a la paga, que cuesta centavos por
  mes y respeta el tope diario. **Si Railway define `GEMINI_FREE_FEATURES` a mano, hay que sumarle
  `rubro_puestos`** (si no, va siempre por la paga).
- **Paso 3 — formularios** (`be07344` backend, `298a319` frontend): migración `f6b8d0e2a4c7`;
  editor, respuestas, CSV, link público `/formulario/<token>` (noindex), asociación por sesión o
  mail, sugerencia por nombre confirmada por una persona, retención de 12 meses sin cuenta.
- **Paso 4 — Calificador de formularios** (`ce89a3b` + arreglos): agente `calificador_formularios`
  (clave paga, feature `formularios`, interruptor `formularios_ia_activa`), cita literal validada
  por código, puntaje por código, `forms_ai_tick` cada 5 min. La oposición a la IA se vuelve a
  mirar al calificar y al asociar a mano. Lo que el tachado de datos deja vacío no cuenta.
  **Cambio respecto de §2.3:** el "Revisor de preguntas" quedó como **reglas fijas sin IA**
  (`formularios.revisar_preguntas`: datos protegidos + preguntas de personalidad), no como agente
  de la clave gratis: no cuesta nada, no falla por cuota y alcanza para lo que tiene que avisar.
- **Paso 6 — desbloqueo gratis del mes** (`49c3556` + arreglos): `plans.free_recommendation_unlocks_per_month`
  (la migración `a7c9e1f3b5d8` pone **1 en todos los planes que existen**), `talent_unlocks` sin
  pack (`free_month`, `job_id`), solo para los perfiles de la Base que la IA le muestra a esa
  empresa en esa búsqueda; mes calendario argentino, no se acumula. **No hay pantalla de admin
  para editar planes:** cambiar el cupo de un plan es `PATCH /admin/plans/{id}` (o a mano en la
  base) hasta que exista.
- **Paso 5 — «Buscá con IA» en el admin** (`/dashboard/admin/buscar-con-ia`, interruptor
  `buscador_ia_admin_activo`, migración `b8d0f2a4c6e9`): la frase (sin contacto ni edad) pasa
  por el agente **Requisitos** (puede ir por la clave gratis: no hay datos personales; feature
  `requisitos`, no `busqueda`, que es solo-gratis); pgvector ordena por parecido a **toda la
  base elegible** (aceptó 3.0 y no se opuso) sin ninguna llamada por candidato; el **Evaluador**
  corre solo cuando Talency aprieta «Evaluar con IA los 20 primeros» (clave paga, tope del día,
  caché por frase + candidato + ficha). Frases y evaluaciones se borran a los 30 días; las
  evaluaciones entran en la oposición y en el borrado de cuenta. No hay agente nuevo: reusa
  Requisitos y Evaluador.

Migraciones nuevas en la rama (en orden): `c3e5a7b9d1f4`, `d4f6b8c0e2a5`, `e5a7c9d1f3b6`,
`f6b8d0e2a4c7`, `a7c9e1f3b5d8`, `b8d0f2a4c6e9`, `a9c1e3f5b7d0` (marca de IA por puesto).
