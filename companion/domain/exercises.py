"""Guided exercises. The agent picks one; the web page runs it as a timed, step-by-step card."""

EXERCISES = {
    "box_breathing": {
        "title": "Box breathing",
        "rounds": 4,
        "steps": [
            {"text": "Breathe in through your nose", "seconds": 4},
            {"text": "Hold", "seconds": 4},
            {"text": "Breathe out slowly", "seconds": 4},
            {"text": "Hold", "seconds": 4},
        ],
    },
    "long_exhale": {
        "title": "Long-exhale breathing",
        "rounds": 6,
        "steps": [
            {"text": "Breathe in gently", "seconds": 4},
            {"text": "Breathe out slowly, a little longer", "seconds": 6},
        ],
    },
    "grounding_54321": {
        "title": "5-4-3-2-1 grounding",
        "rounds": 1,
        "steps": [
            {"text": "Name 5 things you can see", "seconds": 30},
            {"text": "Notice 4 things you can feel", "seconds": 30},
            {"text": "Listen for 3 things you can hear", "seconds": 25},
            {"text": "Find 2 things you can smell", "seconds": 20},
            {"text": "Notice 1 thing you can taste", "seconds": 15},
        ],
    },
    "muscle_release": {
        "title": "Shoulder and hand release",
        "rounds": 3,
        "steps": [
            {"text": "Lift your shoulders towards your ears and clench your hands", "seconds": 5},
            {"text": "Let everything drop and notice the difference", "seconds": 10},
        ],
    },
}
