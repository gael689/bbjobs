import enum
from datetime import datetime
from sqlalchemy import String, Boolean, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func
from app.models.base import Base, UUIDMixin


class SettingKey(str, enum.Enum):
    """Interruptores que maneja Talency desde su panel.

    La idea es que las estadísticas se construyan una sola vez y Eugenia decida **cuándo**
    publicarlas: hoy el portal tiene poco volumen y un gráfico con 3 postulantes dice más de
    esas 3 personas que del mercado. Cuando crezca, las prende sin que haya que tocar código.
    """
    # ¿El candidato ve los gráficos comparativos contra los demás postulantes de la vacante?
    stats_visibles_para_candidatos = "stats_visibles_para_candidatos"
    # ¿La home muestra el bloque público de estadísticas del mercado?
    stats_visibles_en_landing = "stats_visibles_en_landing"

    # Interruptores de los módulos de mails e IA (MODULOS-MAILS-IA-PLAN.md §3). Apagados hasta
    # que existan las cuentas de Resend / Gemini y Talency decida salir: así se puede deployar el
    # código sin que cambie nada de lo que ve nadie.
    emails_automaticos_activos = "emails_automaticos_activos"
    ia_recomendaciones_activas = "ia_recomendaciones_activas"
    # Modo sombra (auditoría 20/11/2026): con `activas` prendido y `visibles` apagado la IA calcula
    # y Talency ve el resultado en el Centro de IA, pero las empresas no ven recomendados ni
    # reciben avisos. Se prende `visibles` recién cuando termina la etapa de observación.
    ia_recomendaciones_visibles = "ia_recomendaciones_visibles"
    # Venta de la Revisión de CV (v4 §6, riesgo "cobrar sin poder atender"): se apaga si
    # Talency no da abasto.
    revision_cv_activa = "revision_cv_activa"
    # Buscador inteligente de /empleos (Frente 5.2): Gemini traduce la frase a filtros del
    # catálogo. Apagado, el buscador sigue funcionando sin IA.
    busqueda_ia_activa = "busqueda_ia_activa"
    # Asistentes con IA (Frente 6, puntos 3 y 5): redactar la búsqueda (empresas) y sugerir
    # habilidades del catálogo a partir del CV (candidatos). Apagado, las pantallas son las de hoy.
    asistente_ia_activo = "asistente_ia_activo"
    # Aviso a la empresa de que la persona está En proceso o Seleccionada en otra empresa
    # (services/other_processes.py). Interruptor de producto, no de módulo nuevo: apagado hasta
    # que la política de privacidad lo mencione y el candidato pueda oponerse.
    aviso_otros_procesos_activo = "aviso_otros_procesos_activo"
    # Prospección automática (services/email/secuencia.py): las empresas nuevas entran solas a la
    # secuencia de 3 mails. Apagada = pausa: no entra nadie nuevo ni sale nada de la secuencia.
    prospeccion_automatica_activa = "prospeccion_automatica_activa"
    # Calificador de formularios (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §2.3): la IA marca si
    # cada respuesta escrita muestra lo que se busca. Apagado, se ven las respuestas y el puntaje
    # de las preguntas de opción, sin IA.
    formularios_ia_activa = "formularios_ia_activa"
    # «Buscá con IA» del admin (plan §3): Talency describe a quién busca y la IA ordena la base
    # entera (solo perfiles que aceptaron la privacidad 3.0 y no se opusieron). Apagado, queda el
    # buscador de texto, que ya busca en los CV.
    buscador_ia_admin_activo = "buscador_ia_admin_activo"
    # Clasificador de puestos (services/ai/rubros_ia.py): la IA ubica en un rubro los títulos de
    # puesto que las reglas fijas no reconocen, mandando solo el título. Apagado, queda lo de las
    # reglas y esos puestos no tienen rubro.
    rubros_ia_activa = "rubros_ia_activa"


# Apagados por defecto: se publican recién cuando Talency lo decide. Excepción (lanzamiento
# 15/12/2026): el calificador de formularios, «Buscá con IA» y el clasificador de puestos nacen
# prendidos; igual solo funcionan con la compuerta MODULOS_NUEVOS_ACTIVOS abierta.
SETTING_DEFAULTS: dict[SettingKey, bool] = {
    SettingKey.stats_visibles_para_candidatos: False,
    SettingKey.stats_visibles_en_landing: False,
    SettingKey.emails_automaticos_activos: False,
    SettingKey.ia_recomendaciones_activas: False,
    SettingKey.ia_recomendaciones_visibles: False,
    SettingKey.revision_cv_activa: False,
    SettingKey.busqueda_ia_activa: False,
    SettingKey.asistente_ia_activo: False,
    SettingKey.aviso_otros_procesos_activo: False,
    SettingKey.prospeccion_automatica_activa: False,
    SettingKey.formularios_ia_activa: True,
    SettingKey.buscador_ia_admin_activo: True,
    SettingKey.rubros_ia_activa: True,
}

# Interruptores de módulos en desarrollo: con la compuerta MODULOS_NUEVOS_ACTIVOS cerrada no
# se muestran en el panel de admin ni se pueden cambiar (core/features.py).
NEW_MODULE_SETTINGS: frozenset[SettingKey] = frozenset({
    SettingKey.emails_automaticos_activos,
    SettingKey.ia_recomendaciones_activas,
    SettingKey.ia_recomendaciones_visibles,
    SettingKey.revision_cv_activa,
    SettingKey.busqueda_ia_activa,
    SettingKey.asistente_ia_activo,
    SettingKey.prospeccion_automatica_activa,
    SettingKey.formularios_ia_activa,
    SettingKey.buscador_ia_admin_activo,
    SettingKey.rubros_ia_activa,
})


class SiteSetting(UUIDMixin, Base):
    """Un interruptor on/off del sitio.

    Tabla clave-valor a propósito y no columnas fijas: son decisiones de producto que Talency
    prende y apaga, y agregar una no debería costar una migración.
    """
    __tablename__ = "site_settings"

    key: Mapped[SettingKey] = mapped_column(String(100), unique=True, index=True, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
