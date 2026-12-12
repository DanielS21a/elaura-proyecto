// Paso 2 del registro: busca a cada pasajero por RUT y reutiliza sus datos si ya se hospedó antes.
const formularioPasajeros = document.querySelector('[data-url-buscar]');

if (formularioPasajeros) {
  const urlBuscar = formularioPasajeros.dataset.urlBuscar;

  const mostrarEstado = (bloque, texto, tipo) => {
    const estado = bloque.querySelector('[data-estado-rut]');
    const campoRut = bloque.querySelector('.campo-rut');
    estado.className = 'form-text' + (tipo ? ' text-' + tipo : '');
    estado.textContent = texto;
    campoRut.classList.toggle('is-invalid', tipo === 'danger');
  };

  // Parte informativa en amarillo y la advertencia de ya hospedado en rojo.
  const mostrarEstadoHospedado = (bloque, parteNormal, parteAtencion) => {
    const estado = bloque.querySelector('[data-estado-rut]');
    const campoRut = bloque.querySelector('.campo-rut');
    estado.className = 'form-text';
    estado.textContent = '';

    const normal = document.createElement('span');
    normal.className = 'text-warning';
    normal.textContent = parteNormal;

    const atencion = document.createElement('span');
    atencion.className = 'text-danger fw-semibold';
    atencion.textContent = parteAtencion;

    estado.append(normal, atencion);
    campoRut.classList.remove('is-invalid');
  };

  const buscar = async (bloque) => {
    const campoRut = bloque.querySelector('.campo-rut');
    const rut = campoRut.value.trim();
    if (!rut) {
      mostrarEstado(bloque, '', '');
      return;
    }
    // Evita repetir la búsqueda si el RUT no cambió desde la última vez.
    if (campoRut.dataset.buscado === rut) return;

    mostrarEstado(bloque, 'Buscando…', 'secondary');
    try {
      const respuesta = await fetch(urlBuscar + '?rut=' + encodeURIComponent(rut), {
        headers: { Accept: 'application/json' },
      });
      const datos = await respuesta.json();

      if (datos.error) {
        mostrarEstado(bloque, datos.error, 'danger');
        return;
      }
      if (datos.rut) campoRut.value = datos.rut;
      campoRut.dataset.buscado = campoRut.value;

      if (datos.encontrado) {
        ['nombre', 'telefono', 'correo'].forEach((campo) => {
          const entrada = bloque.querySelector(`[data-campo="${campo}"]`);
          if (datos[campo]) entrada.value = datos[campo];
        });
        let texto = `Pasajero registrado: se cargaron sus datos (${datos.estadias} estadía${datos.estadias === 1 ? '' : 's'} anterior${datos.estadias === 1 ? '' : 'es'}). Puedes actualizarlos.`;
        if (datos.hospedaje_activo) {
          const atencion = ` Atención: ya está hospedado en el hospedaje N° ${datos.hospedaje_activo}.`;
          mostrarEstadoHospedado(bloque, texto, atencion);
        } else {
          mostrarEstado(bloque, texto, 'success');
        }
      } else {
        mostrarEstado(bloque, 'RUT válido. Pasajero nuevo: ingresa sus datos.', 'primary');
        bloque.querySelector('[data-campo="nombre"]').focus();
      }
    } catch (error) {
      mostrarEstado(bloque, 'No se pudo buscar el pasajero. Ingresa sus datos manualmente.', 'warning');
    }
  };

  formularioPasajeros.querySelectorAll('[data-pasajero]').forEach((bloque) => {
    const campoRut = bloque.querySelector('.campo-rut');

    bloque.querySelector('[data-buscar-rut]').addEventListener('click', () => {
      delete campoRut.dataset.buscado;
      buscar(bloque);
    });
    campoRut.addEventListener('blur', () => buscar(bloque));
    // Enter en el RUT busca al pasajero en vez de enviar el formulario.
    campoRut.addEventListener('keydown', (evento) => {
      if (evento.key === 'Enter') {
        evento.preventDefault();
        delete campoRut.dataset.buscado;
        buscar(bloque);
      }
    });
  });
}

// Paso 3: al generar los consentimientos (se abren en otra pestaña) se habilita su confirmación.
const generarConsentimientos = document.querySelector('[data-generar-consentimientos]');

if (generarConsentimientos) {
  generarConsentimientos.addEventListener('click', () => {
    const estado = document.querySelector('[data-estado-consentimientos]');
    estado.className = 'badge text-bg-success';
    estado.textContent = 'Generados';
    document.getElementById('id_consentimiento_firmado').disabled = false;
  });
}

// Paso 3: el botón de pago solo se habilita con ambas confirmaciones marcadas.
const botonPagar = document.getElementById('btn-pagar');
const aceptaPrecio = document.getElementById('id_acepta_precio');
const consentimientoFirmado = document.getElementById('id_consentimiento_firmado');

if (botonPagar && aceptaPrecio && consentimientoFirmado) {
  const actualizarBotonPagar = () => {
    botonPagar.disabled = !(aceptaPrecio.checked && consentimientoFirmado.checked);
  };
  aceptaPrecio.addEventListener('change', actualizarBotonPagar);
  consentimientoFirmado.addEventListener('change', actualizarBotonPagar);
  actualizarBotonPagar();
}
