# Derecho español: lee el BOE
La API abierta de legislación consolidada no pide cuenta. Con `curl -fsSL`, sobre `https://www.boe.es/datosabiertos/api/legislacion-consolidada`:
1. Busca la norma: `-G` con `-H 'Accept: application/json'` y `--data-urlencode 'query={"query":{"query_string":{"query":"titulo:(arrendamientos AND urbanos)"}}}'`. En la búsqueda van solo palabras del título, nunca datos de la persona.
2. Índice: `…/id/<BOE-A-…>/texto/indice`. Artículo: `…/id/<BOE-A-…>/texto/bloque/<id>`, ambos con `-H 'Accept: application/xml'`.
3. El bloque trae todas sus redacciones: vale la de mayor `fecha_vigencia` que no pase de la fecha del caso. Mira las transitorias y la disposición de entrada en vigor o efectos.
4. Si la descarga falla, no contestes de memoria: repite una vez y, si sigue, dilo.
