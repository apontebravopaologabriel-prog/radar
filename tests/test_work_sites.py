import pytest

from radar.work_sites import additional_worksite


@pytest.mark.parametrize(('description', 'location', 'expected'), [
    ('Disponibilidad para laborar en Chorrillos y trasladarse a Planta Lurín. Funciones: distribución.', 'Lima', 'Lurín'),
    ('Modalidad híbrida: 2 días en Huachipa y resto en la sede.', 'San Borja', '2 días en Huachipa'),
    ('Disponibilidad para trasladarse a nuestras sedes de Comas, San Juan de Lurigancho y San Juan de Miraflores.',
     'Lima', 'San Juan de Miraflores'),
    ('Residir en zonas aledañas a Los Olivos: Comas, Puente Piedra.', 'Los Olivos', None),
    ('Movilidad desde San Borja a Lurín los días presenciales.', 'Lurín', None),
    ('Sedes disponibles: San Isidro, Surco o Chorrillos.', 'Lima', None),
    ('Lunes a sábado: 9 a 7 (2 días hasta las 6:30). Presencial en Ate/Santa Anita.', 'Ate', None),
    ('Chorrillos (sede actual) y Huachipa (a partir del próximo año).', 'Chorrillos', None),
    ('No es necesario trasladarse a Huachipa.', 'San Borja', None),
    ('2 días en Huachipa para capacitación inicial.', 'San Borja', None),
    ('Responsable de gestionar el traslado de carga a Huachipa.', 'San Borja', None),
])
def test_additional_worksite_requires_explicit_work_or_travel(description, location, expected):
    result = additional_worksite(description, location)
    if expected is None:
        assert result is None
    else:
        assert result is not None and expected in result
