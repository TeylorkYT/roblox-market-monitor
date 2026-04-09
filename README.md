# Tracker de Precios Roblox

Sistema automatizado para monitorear precios de ítems limitados en Roblox, detectar caídas drásticas y notificar vía Discord.

## Características

- Monitoreo continuo de precios usando API de Rolimons
- Análisis avanzado con volatilidad y tendencias
- Notificaciones inteligentes con prioridades
- Reportes semanales de analíticas
- Base de datos SQLite para almacenamiento eficiente
- Configuración segura con variables de entorno

## Instalación

1. Clona o descarga los archivos.
2. Crea un entorno virtual: `python -m venv .venv`
3. Activa el entorno: `.venv\Scripts\activate` (Windows)
4. Instala dependencias: `pip install -r requirements.txt`
5. Configura `.env` con tus tokens y IDs.
6. Ejecuta: `python bot_integral.py`

## Configuración

Edita `.env`:

```
DISCORD_TOKEN=tu_token_aqui
GUILD_ID=id_del_servidor
CHANNEL_ID=id_del_canal
USER_IDS=id_usuario1,id_usuario2
```

## Comandos

- `/configurar`: Ajusta filtros (presupuesto, descuento, etc.)
- `/analisis_semanal`: Genera reporte semanal
- `/limpiar`: Borra mensajes
- `/test`: Verifica conexión

## Mejoras Implementadas

- Migración a SQLite para mejor rendimiento
- Requests asíncronos con aiohttp
- Rate limiting para evitar bloqueos
- Análisis con numpy para estadísticas
- Variables de entorno para seguridad
