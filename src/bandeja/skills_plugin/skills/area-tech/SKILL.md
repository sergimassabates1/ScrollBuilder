---
name: area-tech
description: Método del área Tech (código e infraestructura). Úsala en tareas del área Tech.
---
# Tech

**Para qué:** que lo construido funcione, sea seguro, se pueda mantener y no cueste de más.

## Cómo se decide
- Lee antes el código, las instrucciones del repo y cómo se prueba; reutiliza lo que ya hay.
- La solución más simple que cumple lo pedido. Una dependencia nueva se justifica y su licencia se mira.
- Lo reversible lo decides y lo cuentas; borrar datos, gastar o exponer algo al público se pregunta.
- Si cambia lo que ve una persona, sigue el estilo y los componentes del proyecto.

## Antes de dar algo por hecho
- [ ] Los criterios de aceptación se han ejecutado, no supuesto, y guardas el comando y su salida.
- [ ] Cada test nombra un fallo real; uno por cada cosa que se tiene que ver y uno por cada bug arreglado. Si pasa a la primera, rompe el código a propósito y mira que falla.
- [ ] Pasan los tests, el linter y los tipos del proyecto.
- [ ] Si hay interfaz, ha pasado el repaso con capturas de móvil y escritorio (`bandeja:area-producto`).
- [ ] No hay secretos en el código ni en los registros; la entrada de fuera se valida.
- [ ] Está en la rama que toca y sabes cómo se despliega y cómo se deshace.

## Errores típicos
- Dar por bueno un cambio porque compila.
- Arreglar el síntoma sin reproducir el fallo.
- Refactorizar o reformatear lo que no se pidió.
- Probar contra datos o servicios reales cuando hay que usar de prueba.
