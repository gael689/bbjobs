from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from datetime import date
from typing import List

class Settings(BaseSettings):
    ENV: str = "development"
    DEBUG: bool = True
    SECRET_KEY: str

    DATABASE_URL: str
    # Rol de mínimo privilegio para runtime (sin DDL). Alembic necesita CREATE TABLE/ALTER TABLE,
    # que ese rol no tiene — las migraciones corren con esta URL separada (rol con privilegios de
    # owner/DDL) en vez de DATABASE_URL. Si no está seteada, cae a DATABASE_URL (mismo rol para
    # todo) — no rompe nada para quien no haya hecho el split todavía.
    MIGRATIONS_DATABASE_URL: str | None = None

    @field_validator("DATABASE_URL", "MIGRATIONS_DATABASE_URL")
    @classmethod
    def _use_asyncpg_scheme(cls, v: str | None) -> str | None:
        # Railway (y Heroku antes) autogeneran DATABASE_URL con scheme `postgres://` o
        # `postgresql://` — ninguno de los dos es válido para create_async_engine, que necesita
        # `postgresql+asyncpg://`. Sin esto, copiar la URL autogenerada tal cual rompe el arranque.
        if v and v.startswith("postgres://"):
            return "postgresql+asyncpg://" + v[len("postgres://"):]
        if v and v.startswith("postgresql://"):
            return "postgresql+asyncpg://" + v[len("postgresql://"):]
        return v

    ALLOWED_ORIGINS: str = "http://localhost:3000"
    # Para armar back_urls de Mercado Pago (adónde vuelve el usuario tras el checkout).
    FRONTEND_URL: str = "http://localhost:3000"

    # Clerk (auth provider — ver docs/planning/backend/09-migracion-clerk-auth.md)
    CLERK_SECRET_KEY: str = ""
    CLERK_WEBHOOK_SECRET: str = ""
    CLERK_AUTHORIZED_PARTIES: str = "http://localhost:3000"

    SENTRY_DSN: str | None = None

    CLOUDINARY_CLOUD_NAME: str | None = None
    CLOUDINARY_API_KEY: str | None = None
    CLOUDINARY_API_SECRET: str | None = None
    
    # Precios de prueba. Sirven para hacer un cobro real de monto bajo sin tocar el código:
    # se cargan como variable en Railway, se prueba, y para volver al precio de verdad se
    # **borra la variable**. Antes esto obligaba a editar la constante en el backend y sus dos
    # espejos del frontend, deployar, y acordarse de revertir los tres — y si se revertía mal,
    # la empresa veía un precio y se le cobraba otro.
    # Dejar en None en operación normal.
    TALENT_PACK_PRICE: float | None = None
    # Revisión de CV: ARS 15.000 en el código (Gael, 23/11/2026); esta variable lo pisa sin tocar código.
    CV_REVIEW_PRICE: float | None = None
    FEATURED_JOB_PRICE: float | None = None

    # A dónde le decimos a Mercado Pago que mande los avisos de pago. Se manda en CADA
    # preferencia; si queda vacía, MP usa lo que esté configurado en el panel (o nada).
    # En Railway se deduce sola de RAILWAY_PUBLIC_DOMAIN — está sólo para poder pisarla.
    MP_NOTIFICATION_URL: str | None = None
    RAILWAY_PUBLIC_DOMAIN: str | None = None
    # URL pública del backend con el prefijo /api/v1 — se usa en los links de baja de los mails.
    API_PUBLIC_URL: str | None = None

    # Aviso a buscadores al publicar/cerrar una búsqueda (services/indexing.py). Sin variable, no
    # se avisa nada. INDEXNOW_KEY: 8–128 caracteres [a-zA-Z0-9-], la MISMA que en Vercel (el
    # frontend la sirve en /indexnow-key.txt). GOOGLE_INDEXING_CREDENTIALS: el JSON entero de la
    # clave de una cuenta de servicio sumada como propietaria en Search Console.
    INDEXNOW_KEY: str | None = None
    GOOGLE_INDEXING_CREDENTIALS: str | None = None

    MP_ACCESS_TOKEN: str | None = None
    MP_PUBLIC_KEY: str | None = None
    MP_WEBHOOK_SECRET: str | None = None

    # Compuerta de los módulos en desarrollo (mails, IA, Revisión de CV): ver core/features.py.
    # Apagada por defecto; en producción NO se prende hasta el lanzamiento. En local, `true`
    # para desarrollar y probar.
    MODULOS_NUEVOS_ACTIVOS: bool = False
    # Desde cuándo rige la versión 3.0 de términos y privacidad (la de los módulos nuevos): el día
    # que se abre la compuerta en producción. Sin valor, se informa la fecha del día. core/legal.py.
    LEGAL_V3_VIGENTE_DESDE: date | None = None

    # Prospección: secreto compartido con el centro de Gael para firmar los lotes que empuja
    # (HMAC-SHA256). Sin secreto, el endpoint responde 503.
    LEADGEN_SYNC_SECRET: str | None = None

    # Mails — Resend. Sin RESEND_API_KEY el sistema funciona igual que antes: los mails se
    # marcan `skipped` en la cola en vez de quedar pendientes (ver MODULOS-MAILS-IA-PLAN.md §3).
    RESEND_API_KEY: str | None = None
    # El dominio del remitente tiene que estar verificado en Resend (SPF/DKIM) o los mails caen
    # en spam o directamente se rechazan.
    # Dos remitentes en dos subdominios de la misma cuenta, para que la reputación de los mails
    # masivos no arrastre a los importantes (el remitente lo elige `catalog.remitente_para`):
    # - avisos.: cuenta, postulaciones, búsquedas y equipo (lo que la persona espera recibir);
    # - novedades.: alertas, recordatorios y campañas (volumen, y lo que más bajas y quejas junta).
    RESEND_FROM_EMAIL: str = "BBJobs <avisos@avisos.bbjobs.com.ar>"
    RESEND_FROM_EMAIL_NOVEDADES: str = "BBJobs Empleos <empleos@novedades.bbjobs.com.ar>"
    RESEND_REPLY_TO: str | None = None
    # Secret de svix (empieza con `whsec_`) del webhook de eventos de Resend.
    RESEND_WEBHOOK_SECRET: str | None = None
    # auto | off | simulate | resend — ver services/email/provider.py. `auto` = resend si hay
    # key, off si no. `simulate` se elige a mano (desarrollo, vista previa para Eugenia).
    EMAIL_MODE: str = "auto"
    # Tope de mails por día (día de Argentina) para el calentamiento del dominio (v3 M3): un
    # dominio nuevo arranca en ~150/día. Se sube a mano semana a semana; 0 = sin tope. Los de la
    # categoría `cuenta` (pagos, verificación) salen aunque se haya llegado al tope.
    EMAIL_DAILY_CAP: int = 150
    # Plan de Resend, sólo para mostrarle a Eugenia el costo (Pro: USD 20 por mes, 50.000 mails).
    RESEND_PLAN_NAME: str = "Pro"
    RESEND_PLAN_USD: float = 20.0
    # Modo prueba: lista de mails separados por coma. Si tiene algo, SÓLO salen mails a esas
    # direcciones (avisos, novedades y prospección); el resto se marca `skipped` con el motivo
    # "modo prueba". Sirve para probar con mails reales sin que les llegue nada a los usuarios.
    # Vacía = funcionamiento normal.
    EMAIL_TEST_RECIPIENTS: str | None = None

    # Prospección (mails a empresas que no están en BBJobs): canal SEPARADO de los avisos, con su
    # propia API key (idealmente otra cuenta de Resend: la política de uso de Resend prohíbe el
    # mail en frío y una suspensión no puede cortar los avisos del portal) y su subdominio.
    # PROSPECT_MODE: auto (resend si hay key, off si no) | off | simulate | resend.
    PROSPECT_MODE: str = "auto"
    PROSPECT_RESEND_API_KEY: str | None = None
    PROSPECT_FROM_EMAIL: str = "Talency · BBJobs <contacto@contacto.bbjobs.com.ar>"
    PROSPECT_REPLY_TO: str | None = None
    # Subdominio que recibe las respuestas de la prospección (MX de Resend), p. ej.
    # `r.contacto.bbjobs.com.ar`. Con él, el Reply-To de cada mail lleva un token
    # (`eugenia+<id>@r.contacto…`) y la respuesta se asocia sola al mail y a la empresa.
    PROSPECT_REPLY_DOMAIN: str | None = None
    # Nunca se envía desde la raíz del dominio: sólo desde subdominios (reputación separada).
    MAIL_ROOT_DOMAIN: str = "bbjobs.com.ar"
    PROSPECT_RESEND_WEBHOOK_SECRET: str | None = None
    # Mails de prospección por día hábil (calentamiento propio; arranca bajo).
    PROSPECT_DAILY_CAP: int = 20

    # IA — Gemini. Los nombres de modelo son variables y no constantes a propósito: Google los
    # rota, y de esa manera cambiarlos no necesita un deploy de código.
    GEMINI_API_KEY: str | None = None
    # 3.5 Flash-Lite: USD 0,30 entrada / 2,50 salida por millón (verificado el 15/11/2026, ver
    # `services/ai/precios.py`). 3.1 Flash-Lite es más barato pero se da de baja el 7/5/2027; 2.5
    # Flash-Lite, mucho más barato, queda como prueba para el Evaluador (IA-AGENTES-PLAN.md §7).
    GEMINI_GENERATION_MODEL: str = "gemini-3.5-flash-lite"
    # El Revisor (IA-AGENTES-PLAN.md §2): segunda opinión solo para los candidatos cerca del corte
    # de 70. Más caro (USD 0,75 / 3,75 hasta el 31/12/2026 y 1,50 / 7,50 desde el 1/1/2027, ver
    # `services/ai/precios.py`), pero son pocos por búsqueda.
    GEMINI_REVIEW_MODEL: str = "gemini-3.8-flash"
    # `-001` y no `-2` por precio (auditoría P11). Se apaga el 14/05/2028; los vectores de uno y
    # otro no son comparables, así que cambiarlo obliga a reindexar todo.
    # Clave del nivel GRATIS de Gemini (proyecto de Google sin facturación), aparte de la paga.
    # Google puede usar lo que se manda por el nivel gratis para mejorar sus productos: por eso
    # SÓLO van por ahí las tareas sin datos personales (`GEMINI_FREE_FEATURES`: avisos de empleo,
    # frases de búsqueda ya sin contactos, borradores de campaña). Nada de CV ni de candidatos.
    # Si la gratis se queda sin cuota, esas tareas pasan a la paga; las de
    # `GEMINI_FREE_ONLY_FEATURES` nunca: sin la gratis, se hacen sin IA.
    GEMINI_FREE_API_KEY: str = ""
    GEMINI_FREE_FEATURES: str = "requisitos,redaccion,busqueda,campana_borrador,campana_audiencia,rubro_puestos"
    GEMINI_FREE_ONLY_FEATURES: str = "busqueda"
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"
    # Reproducibilidad del rerank (auditoría R17): misma semilla y pensamiento mínimo.
    GEMINI_THINKING_LEVEL: str = "minimal"
    # El Revisor (`gemini-3.8-flash`) no acepta "minimal" (Google contesta 400): su piso es "low"
    # (verificado con la clave real el 20/11/2026). "medium" piensa más y cuesta más tokens.
    GEMINI_REVIEW_THINKING_LEVEL: str = "low"
    GEMINI_SEED: int = 20261004
    # El modelo de embeddings permite truncar la dimensión. 768 pesa 4 veces menos que los 3072
    # nativos con una pérdida de calidad que no se nota para ranking de perfiles.
    GEMINI_EMBEDDING_DIM: int = 768
    # Techos duros por corrida de las tareas programadas: si un bug las mete en un bucle, esto
    # es lo que evita que se coman el presupuesto de la cuenta de Google.
    AI_MAX_EMBEDDINGS_PER_RUN: int = 500
    AI_MAX_RERANKS_PER_RUN: int = 50
    # Cuántos candidatos de la Base de Talento (que no se postularon) ve una empresa en las
    # recomendaciones. El resto se muestra tapado, como incentivo al pack de créditos.
    RECS_TALENT_FREE_COUNT: int = 3
    # Con un pack de la Base de Talento activo, la empresa ve más perfiles ciegos por búsqueda.
    RECS_TALENT_PACK_COUNT: int = 10
    # Refrescos manuales de recomendados por empresa y por día (auditoría LLM10).
    RECS_REFRESH_PER_DAY: int = 10
    # Tope de gasto diario en IA (USD). Al pasarlo, la IA se apaga sola hasta mañana y los
    # recomendados siguen con el puntaje híbrido (regla R13). ~USD 30/mes = 1/día.
    # Presupuesto de IA (Gael, 25/11/2026: USD 30 tienen que durar 3 meses). El tope de cada día
    # sale de `pipeline.daily_budget`: lo que queda del mes repartido entre los días que faltan,
    # con más peso los lunes y menos el fin de semana; lo que no se gasta pasa a los días que
    # siguen. `AI_DAILY_BUDGET_USD` es el techo de un solo día. Con el mensual en 0, el tope es fijo.
    AI_MONTHLY_BUDGET_USD: float = 10.0
    AI_DAILY_BUDGET_USD: float = 1.0
    # Peso de cada día, de lunes a domingo.
    AI_WEEKDAY_WEIGHTS: str = "1.5,1.2,1.0,1.0,1.0,0.5,0.4"
    # Perillas de gasto de las recomendaciones: se ajustan desde Railway sin tocar código, según
    # lo que se gaste y cómo salgan los resultados (Gael, 25/11/2026).
    AI_RERANK_TOP_APPLICANTS: int = 20      # postulantes por búsqueda que evalúa la IA
    AI_REVIEW_MIN: int = 65                 # franja del Revisor (modelo caro): alrededor del corte de 70
    AI_REVIEW_MAX: int = 74
    AI_SUMMARY_TOP: int = 3                 # resúmenes de 3 líneas por búsqueda, cada noche
    # WhatsApp de Talency para el renglón de ayuda de los mails de empresas (PDF de Eugenia,
    # 19/10/2026). El link lo arma el render desde acá, nunca desde texto de un usuario. El
    # mismo número está en el frontend (contacto y ConsultaSeleccion).
    TALENCY_WHATSAPP: str = "5492915362225"
    TALENCY_WHATSAPP_DISPLAY: str = "291 536-2225"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def migrations_database_url(self) -> str:
        return self.MIGRATIONS_DATABASE_URL or self.DATABASE_URL

    @property
    def public_api_base_url(self) -> str:
        """Dónde nos pueden llamar desde afuera (links de baja de un click, webhooks). En Railway
        sale sola del dominio público; en local cae a localhost."""
        if self.API_PUBLIC_URL:
            return self.API_PUBLIC_URL.rstrip("/")
        if self.RAILWAY_PUBLIC_DOMAIN:
            return f"https://{self.RAILWAY_PUBLIC_DOMAIN}/api/v1"
        return "http://localhost:8000/api/v1"

    @property
    def email_test_recipients(self) -> frozenset[str]:
        return frozenset(
            m.strip().lower() for m in (self.EMAIL_TEST_RECIPIENTS or "").split(",") if m.strip()
        )

    @property
    def email_provider_configured(self) -> bool:
        return bool(self.RESEND_API_KEY)

    @property
    def ai_provider_configured(self) -> bool:
        return bool(self.GEMINI_API_KEY)

    @property
    def cors_origins(self) -> List[str]:
        return [origin.strip() for origin in self.ALLOWED_ORIGINS.split(",")]

    @property
    def clerk_authorized_parties(self) -> List[str]:
        return [party.strip() for party in self.CLERK_AUTHORIZED_PARTIES.split(",")]

settings = Settings()
