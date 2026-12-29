# Cola de publicación: que todo lo aprobado llegue solo a producción (SB-679)

Investigación del 2026-12-29. No hay nada encendido.

## Medida (15 al 29-12; aprobación escrita en el PR → versión en marcha)

| Cambios que tocan la app | n | Mediana | Peor |
|---|---|---|---|
| Todos | 375 | 37 min | 200,2 h (aprobado cinco veces: siguió cambiando) |
| Los de este repo (desde el 26-12) | 91 | 4,4 h | 28,1 h |
| Los fusionados desde que se instala a mano (28-12, 19:33) | 22 | 2,6 h | 12,7 h |

- Más de 2 h: 132 de 384 (los 375 y 9 sin fusionar). Lo que más pesó: esperar la fusión 49, volver a aprobar 44, esperar la instalación 39.
- Se cuenta desde la primera aprobación. Fuera: 225 PR que no cambian la app, 5 sin aprobación escrita y 4 cuyo commit no está en local.
- Desde el 28-12 instalar tarda 3 min de mediana; lo lento es la fusión (2,4 h). El desplegador solo no basta: hace falta la cola.
- Una pasada de pruebas en el PC: 13,6 min de mediana (19 pasadas).

## Los cinco huecos

| Hueco | Comprobado |
|---|---|
| 1. La fase solo cuenta si el cambio tiene tarea | Sí: `git_tareas.collect` parte de los ids de tarea |
| 2. Sin copia desplegada, el camino acaba al fusionar | Sí: `leer_proyecto` pone «integrado». La versión instalada está en el `direct_url.json` del paquete |
| 3. Sin una orden viva no se fusiona nada | Sí: 6 de los 10 aprobados pendientes tenían su orden apuntada y ningún proceso |
| 4. La cola en grupo está apagada | Sí: sin temporizador ni estado, un solo repo fijo y exige el CI de GitHub |
| 5. El desplegador no lleva Scroll Builder | Sí: vigila cuatro objetivos y ninguno es la versión instalada |

## Vías

| | A. Ampliar la cola del repo antiguo | **B. Cola dentro de Scroll Builder** | C. Cola de GitHub |
|---|---|---|---|
| Proyecto sin GitHub | No | Sí | No |
| Instala, comprueba y vuelve atrás | Con otro servicio | Sí, en la misma cola | No |
| Si se apaga el PC | Se para y sigue al encender | Igual | Prueba en la nube, pero no instala |
| Pagar a GitHub | No | No | No, pero pide pasar los repos a una organización |
| Riesgo | Sigue atado a un repo que ya no se usa | Es pieza nueva: empieza apagada y con un proyecto | Fuera de nuestro control |

Recomendada: **B**, reutilizando de `sb.cola` las reglas (aprobado vigente, unión recalculada, turno) y de `sb.despliegue` la vuelta atrás.

## Reglas que salen del ensayo

1. Un servicio aparte de la app (la app se reinicia al instalar) que repite una pasada corta. El estado, en SQLite; cada fase se apunta antes de hacerla y repetirla no hace daño.
2. **Instalar y comprobar antes de guardar en `main`.** Así un cambio que no arranca nunca deja `main` roto ni hay que deshacerlo.
3. El resultado de las pruebas se guarda por contenido: si el proceso muere, lo ya probado vale.
4. Con un rojo, buscar al culpable repitiendo solo las pruebas que fallaron, y la batería entera una vez al final. El ensayo repite la entera y le cuesta 6 pasadas: con 13,6 min cada una serían unos 82, peor que ir de uno en uno.
5. Si `main` ya falla, no se culpa a nadie: se para y se dice.
6. Solo entra el commit exacto que se aprobó.

## Ensayo

`cola-publicacion/ensayo.sh` (Linux con systemd de usuario; crea y para sus propias unidades `ensayo679-*`). Cuatro cambios, uno roto y uno sin tarea; `kill -9` en plena prueba y otro recién instalado sin comprobar. Cuatro ensayos, cuatro iguales: el roto apartado con su motivo y los otros tres en producción. Un quinto, que pasa las pruebas y no arranca, vuelve solo a la versión anterior.

**Sin ensayar:** GitHub de verdad (el origen era un repo local), apagar el equipo (se simuló matando el proceso) y dos proyectos a la vez.
