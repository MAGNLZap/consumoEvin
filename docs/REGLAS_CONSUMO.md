# Reglas de consumo — Interoperador v2 (DINARDAP)

Fuentes: *Manual de operatividad de Servicios Web Interoperabilidad v2* (DINARDAP, 25-jul-2017) y pruebas registradas en `APP-25156.txt` (17-dic-2026).

## 1. Servicio

| Aspecto | Valor |
|---|---|
| Tipo | SOAP 1.1, respuesta XML |
| Endpoint / WSDL | `https://interoperabilidad.dinardap.gob.ec/interoperador-v2?wsdl` |
| Namespace | `http://interoperabilidad.dinardap.gob.ec/interoperador/` (prefijo `int`) |
| Operación | `consultar` (única para todos los paquetes) |
| Autenticación | HTTP Basic (usuario y clave entregados por DINARDAP en sobre cerrado) |
| TLS | El servidor **no envía el certificado intermedio** (Sectigo Public Server Authentication CA OV R36). Windows lo resuelve solo; Python/Java no. Se usa `certs/dinardap_ca.pem` (intermedio + raíz pública) |
| Chunking | El ejemplo oficial lo desactiva (`AllowChunking=false`): enviar `Content-Length` |
| Credencial inválida | El manual indica que la respuesta llega **vacía** (sin error explícito) |

## 2. Request

Todos los paquetes usan el mismo sobre; solo cambia la lista de `parametro` (nombre/valor). `codigoPaquete` es siempre obligatorio.

```xml
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"
                  xmlns:int="http://interoperabilidad.dinardap.gob.ec/interoperador/">
  <soapenv:Header/>
  <soapenv:Body>
    <int:consultar>
      <parametros>
        <parametro><nombre>codigoPaquete</nombre><valor>{CODIGO}</valor></parametro>
        <parametro><nombre>{PARAM}</nombre><valor>{VALOR}</valor></parametro>
        <!-- 0..n parámetros adicionales -->
      </parametros>
    </int:consultar>
  </soapenv:Body>
</soapenv:Envelope>
```

Parámetros comunes según el manual: `identificacion` (cédula/RUC), `codigoPaquete`. Los paquetes especiales admiten parámetros propios (ej. `tipoConsulta`, `valor`).

## 3. Respuesta exitosa (estructura genérica)

Según las clases que genera el WSDL (`Paquete`, `Entidades`, `Entidad`, `Filas`, `Fila`, `Columnas`, `Columna`):

```
consultarResponse
└── paquete
    └── entidades
        └── entidad          (1..n)  ← una "tabla" de la fuente
            └── filas
                └── fila     (0..n)  ← un registro
                    └── columnas
                        └── columna (campo, valor)
```

Consecuencia: la respuesta es **clave/valor genérica**; los nombres de columna los define cada paquete y no vienen tipados (todo es texto).
Confirmado con respuestas reales de 8144 y 8143 (18-dic-2026): `entidad` trae `<nombre>` (ej. "SGR EVENTO NUCLEOS FAMILIARES") y `paquete` trae `<numeroPaquete>`.

## 4. Respuesta de error (SOAP Fault)

```xml
<soap:Fault>
  <faultcode>soap:Server</faultcode>
  <faultstring>Error al consultar</faultstring>
  <detail>
    <ns2:consultarFault>
      <faultCode>13</faultCode>
      <faultString>13:FUENTE DE INFORMACIÓN INACTIVA</faultString>
      <faultMessageUser>...</faultMessageUser>
      <timeStamp>2026-12-17 10:30:03</timeStamp>
    </ns2:consultarFault>
  </detail>
</soap:Fault>
```

Códigos observados:

| faultCode | Significado | Tratamiento propuesto |
|---|---|---|
| 13 | Fuente de información inactiva | Registrar el error y reintentar más tarde; no tocar los datos vigentes |
| 14 | Error inesperado (la fuente devolvió HTTP 404) | Registrar el error con el detalle; revisar con DINARDAP o con la fuente |
| (vacío) | Credenciales inválidas (según el manual) | Fallar la ejecución con un error de autenticación |

## 5. Paquetes asignados (APP-25156)

| Código | Nombre | Parámetro de entrada | Ejemplo | Estado al 18-dic-2026 |
|---|---|---|---|---|
| 8144 | MTDH_SGR_EVENT_NUCLEOS_FAMILIARES | `codigoEvento` | `2023-1803` | ✅ OK (el 17-dic dio fault 13) |
| 8143 | MTDH_SNGR_EVENT_MIEM_FAMILIARES | `nucleoFamiliarId` | `4925` | ✅ OK, pero ~10% de núcleos fallan siempre |
| 8145 | MTDH_SGR_EVENT_FUENT253 | `codigoEvento` | `2023-1803` | ✅ OK desde el 18-dic (tarde): cabecera del evento, entidad `SGR EVENTO`, 33 campos |

Dependencia confirmada: **evento → núcleos (8144) → miembros (8143) por `nucleoFamiliarId`** (campo presente en ambos). 8145 se consulta por el mismo evento y devuelve su cabecera: es el padre lógico de los núcleos (une por `codigo_evento`).

## 6. Reglas operativas derivadas

1. Una consulta se identifica por `codigoPaquete` + sus parámetros ordenados (ej. `8143|nucleoFamiliarId=4925`).
2. El `timeStamp` del fault y los metadatos del sobre no forman parte de los datos: se excluyen al comparar cambios.
3. Un fault nunca borra ni reemplaza datos anteriores.
4. Las credenciales y la URL se leen de variables de entorno, nunca del código.
5. La respuesta contiene datos personales (cédulas, núcleos familiares): acceso restringido y retención definida (LOPDP).
