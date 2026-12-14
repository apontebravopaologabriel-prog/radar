import pytest

from radar.work_sites import additional_worksite


@pytest.mark.parametrize(('description', 'location', 'expected'), [
    ('Disponibilidad para laborar en Chorrillos y trasladarse a Planta Lurín. Funciones: distribución.', 'Lima', 'Lurín'),
    ('Modalidad híbrida: 2 días en Huachipa y resto en la sede.', 'San Borja', '2 días en Huachipa'),
    ('Disponibilidad para trasladarse a nuestras sedes de Comas, San Juan de Lurigancho y San Juan de Miraflores.',
     'Lima', 'San Juan de Miraflores'),
    ('Residir en zonas aledañas a Los Olivos: Comas, Puente Piedra.', 'Los Olivos', None),
    ('Movilidad desde San Borja a Lurín los días presenciales.', 'Lurín', None),
    ('Sedes disponibles: San Isidro, Surco o Chorrillos.', 'Lima', 'Sedes alternativas'),
    ('Lunes a sábado: 9 a 7 (2 días hasta las 6:30). Presencial en Ate/Santa Anita.', 'Ate', None),
    ('Chorrillos (sede actual) y Huachipa (a partir del próximo año).', 'Chorrillos', None),
    ('No es necesario trasladarse a Huachipa.', 'San Borja', None),
    ('2 días en Huachipa para capacitación inicial.', 'San Borja', None),
    ('Responsable de gestionar el traslado de carga a Huachipa.', 'San Borja', None),
    ('Disponibilidad para trabajar en Huachipa 2 veces por semana.', 'San Borja', 'Huachipa 2 veces'),
    ('Disponibilidad para asistir al almacén de Huachipa 2 veces por semana.', 'San Borja', 'Huachipa 2 veces'),
    ('Modalidad híbrida: 2 veces por semana se asiste a oficina en Chorrillos o en La Molina.', 'Lima', 'Sedes alternativas'),
    ('Híbrida (2 días presenciales en sede La Molina o Chorrillos / 3 días remotos).', 'Lima', 'Sedes alternativas'),
    ('Sede Cercado de Lima, con desplazamientos ocasionales a Independencia.', 'Lima', 'desplazamientos ocasionales a Independencia'),
    ('Equipo en Chorrillos, con disponibilidad para realizar visitas quincenales a Planta de Ventanilla.', 'Chorrillos', 'visitas quincenales a Planta de Ventanilla'),
    ('Disponibilidad para trabajar de manera presencial en Santa Anita y Surco.', 'Santa Anita', 'Santa Anita y Surco'),
    ('Disponibilidad para trabajar presencialmente en Huachipa y Ventanilla.', 'Ventanilla', 'Huachipa y Ventanilla'),
    ('Disponibilidad para trabajar 3 días presenciales en Villa El Salvador y las oficinas ubicadas en San Isidro.', 'Lima', 'San Isidro'),
    ('Una vez por semana en la Clínica CREO (SMP) y sede San Isidro.', 'San Martín de Porres', 'Una vez por semana'),
    ('Disponibilidad para laborar en San Borja, Villa El Salvador, Callao y Ventanilla (rotar entre sedes).', 'Lima', 'rotar entre sedes'),
    ('Disponibilidad para visitar las sedes en Miraflores, San Isidro y San Borja.', 'Lima', 'visitar las sedes'),
    ('Lugar de trabajo: Comas y Oficinas de Magdalena según asignación.', 'Comas', 'Sedes alternativas'),
    ('Trabajar en Huachipa en turnos rotativos, 6 días a la semana.', 'Huachipa', None),
    ('Programar el inventario de Huachipa 2 veces al año.', 'Lima', None),
    ('Movilidad de acercamiento desde Puente Santa Anita hacia nuestra sede de Lurín.', 'Lurín', None),
    ('Surco (actualmente), con proyección de traslado a San Isidro.', 'Surco', None),
    ('Elaborar reportes de ventas de todas las sedes (Pueblo Libre, Surco).', 'Pueblo Libre', None),
    ('Reportes diarios, semanales y mensuales de ventas de todas las sedes (Pueblo Libre, Surco).', 'Pueblo Libre', None),
    ('¿Cuál es tu expectativa salarial en RXH? Lugar de trabajo: Miraflores.', 'Lima', None),
    ('Oficina y Almacén Central en Lince y otro almacén en Villa El Salvador.', 'Lince', 'Villa El Salvador'),
    ('Coordinadores de Almacén para tiendas en Jockey Plaza (Santiago de Surco) y Plaza San Miguel (San Miguel).', 'Chorrillos', 'San Miguel'),
    ('AUXILIAR VOLANTE (AGENCIAS: Ate Vitarte, Huaycán, Huachipa, Santa Clara).', 'Ate', 'Huachipa'),
    ('Disponibilidad para laborar en Pueblo Libre (descanso 1 día a la semana).', 'Lima', None),
    ('Posiciones: (1) Asistente de Operaciones Sede Rímac (1) Asistente de Operaciones Sede San Juan de Miraflores.', 'Rímac', 'Sede San Juan de Miraflores'),
    ('Disponibilidad para rotar entre San Luis (9:00 a. m. a 6:00 p. m.) y Miraflores (10:00 a. m. a 8:00 p. m.).', 'Surco', 'Miraflores (10:00 a. m.'),
    ('Lugar de trabajo: San Martín de Porres y Surco (según requerimiento de la operación).', 'Surco', 'Sedes alternativas'),
    ('Lugar de Trabajo base: Surquillo / Santa Anita.', 'Surquillo', 'Sedes alternativas'),
    ('Lugar de trabajo: Av. Asturias 568, Ate.', 'Santa Anita', 'Ubicación distinta en el aviso'),
    ('Disponibilidad para trabajar presencialmente en La Victoria.', 'Lince', 'Ubicación distinta en el aviso'),
    ('Nos encontramos en búsqueda de personas para nuestra sede San Isidro.', 'Surco', 'Ubicación distinta en el aviso'),
    ('Sede Ventanilla, Callao.', 'Ventanilla', None),
    ('Planta industrial ubicada en Huachipa - Ate Vitarte.', 'Huachipa', None),
    ('Lugar de trabajo: Av. La Molina 200, Ate.', 'Ate', None),
    ('Disponibilidad para laborar en el Callao.', 'Carmen de la Legua Reynoso', None),
])
def test_additional_worksite_requires_explicit_work_or_travel(description, location, expected):
    result = additional_worksite(description, location)
    if expected is None:
        assert result is None
    else:
        assert result is not None and expected in result


def test_additional_worksite_can_use_places_named_in_the_title():
    result = additional_worksite('Funciones generales de almacén.', 'San Isidro', 'Asistente de Operaciones en San Isidro y Santa Anita')
    assert result is not None and 'Santa Anita' in result
