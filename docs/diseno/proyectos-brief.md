# Brief: «Proyectos», el proyecto por vistas

Móvil primero; en escritorio, la misma columna centrada (640 px máx.). Lista → portada → una vista por pantalla.
Estética: la de la app (`DESIGN.md` §1.1 y §3).

- **Para quién:** quien lleva varios proyectos y quiere mirar uno y tratarlo sin que todo le salga a la vez.
- **Objetivo:** ver a dónde va un proyecto y cambiarlo o aceptarlo en el sitio. Después, su marca y su contenido.
- **En 5 segundos:** el objetivo de ahora, cuánto lleva y qué hay detrás de cada puerta.

| Pantalla | Qué se ve | Detrás de un botón |
|---|---|---|
| Lista | Por proyecto: logo o inicial, nombre, estado, objetivo, avance y lo que se está haciendo | |
| Portada | ‹ · nombre · **Objetivos** (el de ahora en grande, tramos, «Cambiar») · «Te espera» · demo · 2 × 2 (Marca, Contenido, Trabajo, Finanzas) · Aprendizajes, la última | |
| Objetivos | Escalera destino → mes → semana → día, cada objetivo con su anillo de avance; los propuestos con «Aceptar» y «Descartar»; el nivel vacío, «Poner objetivo» | Tareas, «Cambiar», «Logrado»; los logrados |
| Marca | Guía de marca: logo y lema, variantes, color, letra, voz (se dice / no se dice), personaje **opcional**, referencias | Texto entero, reglas del personaje, más imágenes |
| Contenido | Calendario del mes (miniatura y punto del estado por día), lo del día elegido y lo entregado | Cada publicación: imagen o vídeo, fecha, estado y texto |
| Trabajo | Abiertas, en marcha, en cola y hechas en 7 días; tokens de la semana; lo hecho | |
| Finanzas | Las tareas del área Finanzas. Sin ingresos ni gastos: la app no los tiene, y lo dice | |
| Aprendizajes | Lo aprendido que vale aquí, con ✓ (siempre), ✕ (nunca) o •, y «Pausar» | Los generales |

## De dónde sale cada cosa
- **Objetivos:** el árbol de la app (`goals`). Aceptar, cambiar, poner y lograr usan las rutas que ya había.
- **Marca y calendario:** lo que guarda el plugin «Lanza tu Marca», en las marcas cuyo `proyecto` es este; una marca
  sin proyecto cuenta si se llama como él. Lo entregado y aún no sumado (el plugin sin abrir) también sale. Se lee,
  no se escribe. Sin plugin, la marca es la identidad que ya tenía el proyecto.
- **Aprendizajes:** `aprendizajes`, los del proyecto y los generales.

## Reglas
- **Solo lo que la app ya guarda.** Ni cifras estimadas ni recogidas nuevas.
- **Sin redes sociales:** ni apartado ni nombres de redes, aunque el plugin las guarde.
- **Vacío:** el dibujo de lo que habrá, una frase y un solo botón (casi siempre «Pedírselo a Claude», que deja el
  mensaje escrito en ese proyecto sin enviarlo).
- **Volver:** «‹» arriba a la izquierda, al nivel anterior. Tocar «Proyectos» en la barra vuelve a la lista.
- No cambia la barra de abajo ni el Feed. «Tus proyectos» (ordenador) sigue igual y abre la portada.
