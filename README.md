# Selector de bombas de pulpa

Programa de escritorio para preseleccionar bombas de pulpa en impulsión de relaves: tonelaje, % de sólidos,
líneas, bombas en booster o paralelo, singularidades, desnivel y diámetro HDPE.

## Descargar

En la sección **Releases** de este repositorio:

| Sistema | Archivo |
|---|---|
| Windows | `Selector_Bombas_Windows.exe` |
| Mac con chip Apple (M1 o posterior) | `Selector_Bombas_Mac_AppleSilicon.zip` |
| Mac con chip Intel | `Selector_Bombas_Mac_Intel.zip` |

Los programas no están firmados digitalmente:

- **Windows:** si aparece SmartScreen, "Más información" y "Ejecutar de todas formas".
- **Mac:** descomprime, intenta abrir una vez y autorízalo en Ajustes del Sistema > Privacidad y seguridad.

También se puede ejecutar con Python 3: `python3 selector_bombas.py`

## Advertencia

Herramienta de preselección. Las curvas son lecturas aproximadas de hojas publicadas por CNSME (agua limpia).
Verifica NPSH (NPSHr estimado), golpe de ariete y presión de carcasa con la descarga cerrada, pero con supuestos
que se declaran en la pestaña **Supuestos**: confirma cada uno con la hoja de datos del proveedor. Valida con el
proveedor antes de comprar.
Proyecto independiente, sin afiliación con CNSME.

## Verificaciones (desde 1.1)

Pestaña **Verif.** (entradas) y **Verificaciones** (resultados): NPSH disponible según altitud, temperatura y
succión; golpe de ariete en HDPE (Joukowsky o Michaud según el tiempo de cierre); presión de carcasa en serie.

## Desarrollo

```
pip install -r requirements-dev.txt
pytest -q          # pruebas del cálculo, de la lectura de casos y de un fuzz
ruff check .
```

Los casos de proyecto van en `caso_local_no_subir/`, que está en `.gitignore` y que la compilación verifica que no
esté versionado.
