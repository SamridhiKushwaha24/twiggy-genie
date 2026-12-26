from app import commerce as co
from app.db import init_db, seed
from evals.run_evals import new_user

def test_diet_words_do_not_hide_safe_dishes():
    init_db(); seed()
    user = new_user({"diet": "jain", "allergens": ["gluten"], "city": "Delhi"})
    assert co.search_restaurants(user, "jain food, gluten free")
    assert co.query_words("light jain lunch") == []
    assert co.query_words("Chicken Biryani") == ["chicken", "biryani"]
