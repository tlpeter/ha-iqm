import pathlib, pytest
import custom_components
custom_components.__path__.append(str(pathlib.Path(__file__).parents[1] / "custom_components"))

@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield
