// Filtra en el navegador las filas de una tabla de pasajeros según el texto buscado.
document.querySelectorAll('[data-filtro-tabla]').forEach((formulario) => {
  const tabla = document.getElementById(formulario.dataset.filtroTabla);
  const campo = formulario.querySelector('input[type="search"]');
  const filas = tabla.querySelectorAll('tbody tr');
  const sinResultados = tabla.parentElement.querySelector('[data-sin-resultados]');

  const filtrar = () => {
    // Se ignoran puntos para poder buscar el RUT con o sin formato (12.345.678-9).
    const texto = campo.value.trim().toLowerCase().replaceAll('.', '');
    let visibles = 0;
    filas.forEach((fila) => {
      const coincide = fila.dataset.busqueda.includes(texto);
      fila.hidden = !coincide;
      if (coincide) visibles += 1;
    });
    if (sinResultados) sinResultados.hidden = visibles > 0;
  };

  formulario.addEventListener('input', filtrar);
  formulario.addEventListener('submit', (evento) => evento.preventDefault());
});
