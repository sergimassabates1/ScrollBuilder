"""La llamada de voz de la bandeja.

Este paquete no importa nada fuera de `bandeja`. Lo que cada extensión añade a la llamada entra por
`Extension.llamada` (`ganchos.py`); los motores (Gemini Live, Qwen Omni, el falso de las pruebas)
son proveedores de la capacidad `llamada` (`motor.py`).
"""
