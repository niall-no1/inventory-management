<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.budget') }}</h3>
        </div>
        <div class="budget-display">{{ formatMoney(budget) }}</div>
        <input
          type="range"
          v-model.number="budget"
          :min="0"
          :max="maxBudget"
          :step="100"
          class="budget-slider"
        />
        <div class="budget-summary">
          <span>{{ t('restocking.allocated') }}: {{ formatMoney(totalCost) }}</span>
          <span>{{ t('restocking.remaining') }}: {{ formatMoney(remainingBudget) }}</span>
        </div>
      </div>

      <div v-if="submitResult" class="success-note">
        {{ t('restocking.orderPlaced', { orderNumber: submitResult.order_number }) }}
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommended') }}</h3>
        </div>
        <div v-if="recommendations.length === 0" class="empty-state">
          {{ t('restocking.noRecommendations') }}
        </div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.demandGap') }}</th>
                <th>{{ t('restocking.table.qty') }}</th>
                <th>{{ t('restocking.table.unitCost') }}</th>
                <th>{{ t('restocking.table.lineCost') }}</th>
                <th>{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in recommendations" :key="item.item_sku">
                <td><strong>{{ item.item_sku }}</strong></td>
                <td>{{ translateProductName(item.item_name) }}</td>
                <td>{{ item.gap }}</td>
                <td>{{ item.quantity }}</td>
                <td>{{ formatMoney(item.unit_cost) }}</td>
                <td><strong>{{ formatMoney(item.line_cost) }}</strong></td>
                <td>{{ item.lead_time_days }} {{ t('restocking.days') }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <button class="place-order-btn" :disabled="!canPlaceOrder" @click="placeOrder">
          {{ t('restocking.placeOrder') }}
        </button>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, onMounted, computed } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency } from '../utils/currency'

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, translateProductName } = useI18n()

    const loading = ref(true)
    const error = ref(null)
    const forecasts = ref([])
    const submitting = ref(false)
    const submitResult = ref(null)

    // Slider bounds: 0 to the cost of fully closing every item's demand gap
    const maxBudget = computed(() => {
      const total = forecasts.value.reduce((sum, f) => {
        const gap = Math.max(0, f.forecasted_demand - f.current_demand)
        return sum + gap * f.unit_cost
      }, 0)
      // Round up to the nearest 500 for a cleaner slider max
      return Math.max(500, Math.ceil(total / 500) * 500)
    })

    const budget = ref(0)

    const loadForecasts = async () => {
      try {
        loading.value = true
        error.value = null
        forecasts.value = await api.getDemandForecasts()
        budget.value = Math.round(maxBudget.value / 2)
      } catch (err) {
        error.value = 'Failed to load demand forecasts: ' + err.message
      } finally {
        loading.value = false
      }
    }

    // Greedy demand-gap fill: sort candidates by largest unmet demand gap first
    // (tie-break on cheaper unit cost), then spend down the budget filling each
    // item up to its own gap. Unaffordable items are skipped (not stopped on)
    // so cheaper items further down the list still get a chance to use the
    // remaining budget.
    const recommendations = computed(() => {
      const candidates = forecasts.value
        .map(f => ({ ...f, gap: f.forecasted_demand - f.current_demand }))
        .filter(c => c.gap > 0 && c.unit_cost > 0)
        .sort((a, b) => b.gap - a.gap || a.unit_cost - b.unit_cost)

      let remaining = budget.value
      const result = []

      for (const c of candidates) {
        if (c.unit_cost > remaining) continue
        const qty = Math.min(c.gap, Math.floor(remaining / c.unit_cost))
        if (qty <= 0) continue
        const lineCost = qty * c.unit_cost
        result.push({
          item_sku: c.item_sku,
          item_name: c.item_name,
          quantity: qty,
          unit_cost: c.unit_cost,
          lead_time_days: c.lead_time_days,
          gap: c.gap,
          line_cost: lineCost
        })
        remaining -= lineCost
      }

      return result
    })

    const totalCost = computed(() => {
      return recommendations.value.reduce((sum, r) => sum + r.line_cost, 0)
    })

    const remainingBudget = computed(() => budget.value - totalCost.value)

    const maxLeadTime = computed(() => {
      return recommendations.value.length
        ? Math.max(...recommendations.value.map(r => r.lead_time_days))
        : 0
    })

    const canPlaceOrder = computed(() => {
      return recommendations.value.length > 0 && !submitting.value
    })

    const placeOrder = async () => {
      submitting.value = true
      try {
        const payload = {
          budget: budget.value,
          items: recommendations.value.map(r => ({
            item_sku: r.item_sku,
            item_name: r.item_name,
            quantity: r.quantity,
            unit_cost: r.unit_cost,
            lead_time_days: r.lead_time_days
          }))
        }
        submitResult.value = await api.submitRestockOrder(payload)
      } catch (err) {
        error.value = 'Failed to place order: ' + err.message
      } finally {
        submitting.value = false
      }
    }

    const formatMoney = (v) => formatCurrency(v, currentCurrency.value)

    onMounted(loadForecasts)

    return {
      t,
      currentCurrency,
      translateProductName,
      loading,
      error,
      forecasts,
      submitting,
      submitResult,
      budget,
      maxBudget,
      recommendations,
      totalCost,
      remainingBudget,
      maxLeadTime,
      canPlaceOrder,
      placeOrder,
      formatMoney
    }
  }
}
</script>

<style scoped>
.budget-slider {
  width: 100%;
  accent-color: #667eea;
  cursor: pointer;
  margin: 1rem 0;
}

.budget-display {
  font-size: 2rem;
  font-weight: 700;
  color: #0f172a;
}

.budget-summary {
  display: flex;
  gap: 1.5rem;
  color: #64748b;
  font-size: 0.875rem;
}

.empty-state {
  padding: 2rem;
  text-align: center;
  color: #64748b;
}

.success-note {
  background: #d1fae5;
  color: #065f46;
  padding: 0.75rem 1rem;
  border-radius: 8px;
  margin-bottom: 1rem;
  font-weight: 500;
}

.place-order-btn {
  padding: 0.75rem 1.75rem;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: white;
  border: none;
  border-radius: 8px;
  font-weight: 600;
  cursor: pointer;
  transition: transform 0.2s ease, opacity 0.2s ease;
  margin-top: 1rem;
}

.place-order-btn:hover:not(:disabled) {
  transform: translateY(-2px);
}

.place-order-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
