from aiogram.fsm.state import State, StatesGroup


class WelcomeSG(StatesGroup):
    text = State()
    media = State()
    buttons = State()


class SectionSG(StatesGroup):
    title = State()
    content = State()
    edit_title = State()
    edit_content = State()
    edit_buttons = State()


class BroadcastSG(StatesGroup):
    content = State()
    buttons = State()
    schedule = State()
    confirm = State()


class SettingsSG(StatesGroup):
    back_text = State()
    menu_text = State()
    tz = State()
    rate = State()
    add_admin = State()
    maintenance = State()
